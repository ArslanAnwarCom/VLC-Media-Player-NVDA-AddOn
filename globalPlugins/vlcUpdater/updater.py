# -*- coding: UTF-8 -*-

# GitHub Releases auto-updater for VLC Media Player NVDA Add-on
# Covered by the GNU General Public License.

import html
import json
import os
import re
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

import addonHandler
import config
import core
import globalVars
import gui
from logHandler import log
import wx

addonHandler.initTranslation()

GITHUB_REPO = "ArslanAnwarCom/VLC-Media-Player-NVDA-AddOn"
GITHUB_LATEST_RELEASE_API = "https://api.github.com/repos/%s/releases/latest" % GITHUB_REPO
GITHUB_RELEASES_URL = "https://github.com/%s/releases" % GITHUB_REPO

CONFSPEC = {
	"reportTimeWhenTrackSlips": "boolean(default=true)",
	"autoCheckUpdates": "boolean(default=true)",
	"lastUpdateCheck": "integer(default=0)",
	"skippedVersion": "string(default='')",
}

_checkLock = threading.Lock()
_checkInProgress = False
_updateDialogOpen = False


def ensureConfigSpec():
	"""Ensures all VLC add-on config keys exist in config.conf.spec['VLC']."""
	existing = config.conf.spec.get("VLC")
	if existing is None:
		config.conf.spec["VLC"] = dict(CONFSPEC)
	else:
		for key, spec in CONFSPEC.items():
			if key not in existing:
				existing[key] = spec


def getAddon():
	"""Returns the Addon instance for this add-on, or None."""
	try:
		return addonHandler.getCodeAddon()
	except Exception:
		return None


def getCurrentVersion():
	"""Returns the currently installed add-on version string."""
	addon = getAddon()
	if addon and addon.manifest.get("version"):
		return str(addon.manifest["version"]).strip()
	# Fallback: parse manifest.ini directly from add-on root
	try:
		rootDir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
		manifestPath = os.path.join(rootDir, "manifest.ini")
		if os.path.isfile(manifestPath):
			with open(manifestPath, "r", encoding="utf-8") as f:
				for line in f:
					m = re.match(r"^\s*version\s*=\s*(.+?)\s*$", line)
					if m:
						return m.group(1).strip().strip('"').strip("'")
	except Exception:
		pass
	return "0.0.0"


def getAddonName():
	"""Returns the add-on's manifest name (e.g. 'VLC-Media-Player')."""
	addon = getAddon()
	if addon and addon.manifest.get("name"):
		return str(addon.manifest["name"]).strip()
	return "VLC-Media-Player"


def isLegacySelfAddon(addon):
	"""Returns True if addon is an older v<=1.1.0 build of this add-on under the old 'VLC' ID."""
	if not addon or addon.name.lower() != "vlc":
		return False
	manifest = getattr(addon, "manifest", None) or {}
	url = str(manifest.get("url") or "").lower()
	author = str(manifest.get("author") or "").lower()
	return ("arslananwarcom" in url) or ("arslan anwar" in author)


def normalizeVersionString(versionStr):
	"""Strips leading 'v'/'V' and whitespace from a version/tag string."""
	s = (versionStr or "").strip()
	if s.lower().startswith("v") and len(s) > 1 and s[1].isdigit():
		s = s[1:]
	return s


def parseVersion(versionStr):
	"""Parses a version string like 'V1.0.9' or '1.0.10' into a tuple of ints."""
	clean = normalizeVersionString(versionStr)
	nums = re.findall(r"\d+", clean)
	if not nums:
		return (0,)
	return tuple(int(n) for n in nums)


def isNewerVersion(latestStr, currentStr):
	"""Returns True if latestStr represents a strictly newer version than currentStr."""
	latest = list(parseVersion(latestStr))
	current = list(parseVersion(currentStr))
	maxLen = max(len(latest), len(current))
	latest.extend([0] * (maxLen - len(latest)))
	current.extend([0] * (maxLen - len(current)))
	return tuple(latest) > tuple(current)


def _buildSslContext():
	"""Creates a default SSL context for HTTPS requests."""
	try:
		return ssl.create_default_context()
	except Exception:
		return None


def _openUrl(url, currentVersion, timeout):
	request = urllib.request.Request(url, headers={"User-Agent": "VLC-NVDA-AddOn/%s" % currentVersion})
	return urllib.request.urlopen(request, timeout=timeout, context=_buildSslContext())


def _fetchLatestReleaseFromWebsite(currentVersion):
	"""Gets the latest release from github.com pages, which don't count towards the API rate limit.
	GitHub allows 60 anonymous API requests an hour for each public IP address. Many people can share
	one address, so the limit is easily reached. Returns the same details as fetchLatestRelease.
	"""
	with _openUrl(GITHUB_RELEASES_URL + "/latest", currentVersion, timeout=15) as response:
		# GitHub redirects to /releases/tag/<tag>, or to /releases if nothing is published.
		htmlUrl = response.geturl()
	_base, separator, tagInUrl = htmlUrl.partition("/releases/tag/")
	version = normalizeVersionString(urllib.parse.unquote(tagInUrl))
	if not separator or not version:
		return None

	releaseInfo = {
		"tagName": urllib.parse.unquote(tagInUrl),
		"version": version,
		"title": urllib.parse.unquote(tagInUrl),
		"notes": "",
		"htmlUrl": htmlUrl,
		"downloadUrl": "",
		"assetName": "",
		"assetSize": 0,
	}
	# The version alone is enough to tell the user about an update. Without the package address,
	# the update dialog offers the release page instead of installing the update.
	try:
		page = _readText("%s/expanded_assets/%s" % (GITHUB_RELEASES_URL, tagInUrl), currentVersion)
		releaseInfo["downloadUrl"], releaseInfo["assetName"] = _parseAssets(page)
	except Exception:
		log.debugWarning("Could not get the release package from github.com", exc_info=True)
	try:
		feed = _readText(GITHUB_RELEASES_URL + ".atom", currentVersion)
		releaseInfo["notes"] = _parseNotes(feed, tagInUrl)
	except Exception:
		log.debugWarning("Could not get the release notes from github.com", exc_info=True)
	return releaseInfo


def _readText(url, currentVersion):
	with _openUrl(url, currentVersion, timeout=15) as response:
		return response.read().decode("utf-8", errors="replace")


def _parseAssets(page):
	"""Finds the add-on package in GitHub's list of release files. Returns its address and name."""
	match = re.search(r'href="(/[^"]+/releases/download/[^"]+\.nvda-addon)"', page, re.IGNORECASE)
	if not match:
		return "", ""
	url = "https://github.com" + html.unescape(match.group(1))
	return url, urllib.parse.unquote(url.rpartition("/")[2])


def _parseNotes(feed, tagInUrl):
	"""Finds the notes of a release in the releases feed and returns them as plain text."""
	for entry in feed.split("<entry>")[1:]:
		if '/releases/tag/%s"' % tagInUrl not in entry:
			continue
		match = re.search(r"<content[^>]*>(.*?)</content>", entry, re.DOTALL)
		if not match:
			break
		# The feed holds escaped HTML.
		text = html.unescape(match.group(1))
		text = re.sub(r"<li[^>]*>\s*", "- ", text)
		text = re.sub(r"<br[^>]*>\n?", "\n", text)
		text = html.unescape(re.sub(r"<[^>]+>", "", text))
		text = re.sub(r"\n\s*\n", "\n", text).strip()
		return "" if text == "No content." else text
	return ""


def fetchLatestRelease(currentVersion):
	"""Queries GitHub Releases API and returns parsed release metadata dict, or None if no release exists."""
	req = urllib.request.Request(
		GITHUB_LATEST_RELEASE_API,
		headers={
			"User-Agent": "VLC-NVDA-AddOn/%s" % currentVersion,
			"Accept": "application/vnd.github+json",
		},
	)
	ctx = _buildSslContext()
	try:
		with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
			raw = resp.read().decode("utf-8", errors="replace")
	except urllib.error.HTTPError as e:
		if e.code == 404:
			# Repository has no published releases yet
			return None
		# Most often 403 or 429, because the API rate limit has been reached.
		log.debugWarning("GitHub API request failed (%s), using github.com instead" % e)
		return _fetchLatestReleaseFromWebsite(currentVersion)

	data = json.loads(raw)
	if data.get("draft") or data.get("prerelease"):
		return None

	tagName = (data.get("tag_name") or "").strip()
	version = normalizeVersionString(tagName)
	if not version:
		return None

	downloadUrl = ""
	assetName = ""
	assetSize = 0
	for asset in data.get("assets") or []:
		name = (asset.get("name") or "").strip()
		url = (asset.get("browser_download_url") or "").strip()
		if name.lower().endswith(".nvda-addon") and url:
			downloadUrl = url
			assetName = name
			assetSize = int(asset.get("size") or 0)
			break

	return {
		"tagName": tagName,
		"version": version,
		"title": (data.get("name") or tagName).strip(),
		"notes": (data.get("body") or "").strip(),
		"htmlUrl": (data.get("html_url") or GITHUB_RELEASES_URL).strip(),
		"downloadUrl": downloadUrl,
		"assetName": assetName,
		"assetSize": assetSize,
	}


class UpdateAvailableDialog(wx.Dialog):
	"""Accessible dialog notifying the user of a newer VLC add-on release."""

	def __init__(self, parent, currentVersion, releaseInfo):
		# TRANSLATORS: Title of the update notification dialog
		super(UpdateAvailableDialog, self).__init__(
			parent,
			title=_("VLC Media Player Add-on Update Available"),
			style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
		)
		self.currentVersion = currentVersion
		self.releaseInfo = releaseInfo

		mainSizer = wx.BoxSizer(wx.VERTICAL)

		# TRANSLATORS: Main message in update notification dialog
		introText = _(
			"A new version of the VLC Media Player add-on is available.\n\n"
			"Installed version: {current}\n"
			"Latest version: {latest}"
		).format(current=currentVersion, latest=releaseInfo["version"])
		introLabel = wx.StaticText(self, label=introText)
		introLabel.Wrap(460)
		mainSizer.Add(introLabel, flag=wx.ALL | wx.EXPAND, border=12)

		notes = releaseInfo.get("notes") or _("No release notes provided.")
		# TRANSLATORS: Label for the release notes text box
		notesLabel = wx.StaticText(self, label=_("What's new:"))
		mainSizer.Add(notesLabel, flag=wx.LEFT | wx.RIGHT | wx.TOP, border=12)

		self.notesCtrl = wx.TextCtrl(
			self,
			value=notes,
			style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_WORDWRAP,
			size=(480, 180),
		)
		mainSizer.Add(self.notesCtrl, proportion=1, flag=wx.ALL | wx.EXPAND, border=12)

		btnSizer = wx.BoxSizer(wx.HORIZONTAL)

		if releaseInfo.get("downloadUrl"):
			# TRANSLATORS: Button to download and install the new add-on version
			self.updateBtn = wx.Button(self, wx.ID_YES, label=_("&Update Now"))
			self.updateBtn.SetDefault()
			self.updateBtn.Bind(wx.EVT_BUTTON, self.onUpdateNow)
			btnSizer.Add(self.updateBtn, flag=wx.RIGHT, border=6)

		# TRANSLATORS: Button to open the GitHub release page in a web browser
		self.openPageBtn = wx.Button(self, label=_("&Open Release Page"))
		if not releaseInfo.get("downloadUrl"):
			self.openPageBtn.SetDefault()
		self.openPageBtn.Bind(wx.EVT_BUTTON, self.onOpenPage)
		btnSizer.Add(self.openPageBtn, flag=wx.RIGHT, border=6)

		# TRANSLATORS: Button to skip notifications for this specific release version
		self.skipBtn = wx.Button(self, label=_("&Skip This Version"))
		self.skipBtn.Bind(wx.EVT_BUTTON, self.onSkipVersion)
		btnSizer.Add(self.skipBtn, flag=wx.RIGHT, border=6)

		# TRANSLATORS: Button to close the dialog and be reminded later
		self.laterBtn = wx.Button(self, wx.ID_CANCEL, label=_("Remind Me &Later"))
		self.laterBtn.Bind(wx.EVT_BUTTON, self.onLater)
		btnSizer.Add(self.laterBtn)

		mainSizer.Add(btnSizer, flag=wx.ALL | wx.ALIGN_RIGHT, border=12)

		self.SetSizerAndFit(mainSizer)
		self.CentreOnScreen()
		self.Bind(wx.EVT_CLOSE, self.onLater)

		if hasattr(self, "updateBtn"):
			self.updateBtn.SetFocus()
		else:
			self.openPageBtn.SetFocus()

	def onUpdateNow(self, evt):
		self.EndModal(wx.ID_YES)

	def onOpenPage(self, evt):
		webbrowser.open(self.releaseInfo.get("htmlUrl") or GITHUB_RELEASES_URL)
		self.EndModal(wx.ID_CANCEL)

	def onSkipVersion(self, evt):
		ensureConfigSpec()
		config.conf["VLC"]["skippedVersion"] = self.releaseInfo["version"]
		self.EndModal(wx.ID_NO)

	def onLater(self, evt):
		self.EndModal(wx.ID_CANCEL)


def _downloadAndInstall(releaseInfo, currentVersion):
	"""Downloads the .nvda-addon asset with a progress dialog and installs it via NVDA's addonHandler."""
	downloadUrl = releaseInfo.get("downloadUrl")
	if not downloadUrl:
		webbrowser.open(releaseInfo.get("htmlUrl") or GITHUB_RELEASES_URL)
		return

	gui.mainFrame.prePopup()
	# TRANSLATORS: Progress dialog title while downloading update
	progressDlg = wx.ProgressDialog(
		_("Downloading VLC Media Player Add-on"),
		# TRANSLATORS: Progress dialog message while downloading update
		_("Downloading version %s...") % releaseInfo["version"],
		maximum=100,
		parent=gui.mainFrame,
		style=wx.PD_APP_MODAL | wx.PD_AUTO_HIDE | wx.PD_CAN_ABORT,
	)

	cancelled = {"value": False}
	result = {"path": None, "error": None}

	def worker():
		tempPath = None
		try:
			fd, tempPath = tempfile.mkstemp(prefix="vlc_nvda_update_", suffix=".nvda-addon")
			os.close(fd)
			req = urllib.request.Request(
				downloadUrl,
				headers={"User-Agent": "VLC-NVDA-AddOn/%s" % currentVersion},
			)
			ctx = _buildSslContext()
			with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
				totalSize = int(resp.headers.get("Content-Length") or releaseInfo.get("assetSize") or 0)
				downloaded = 0
				with open(tempPath, "wb") as outFile:
					while True:
						if cancelled["value"]:
							break
						chunk = resp.read(16384)
						if not chunk:
							break
						outFile.write(chunk)
						downloaded += len(chunk)
						if totalSize > 0:
							pct = min(99, int((downloaded * 100) / totalSize))
							wx.CallAfter(_updateProgress, progressDlg, pct, cancelled)
						else:
							wx.CallAfter(_pulseProgress, progressDlg, cancelled)
			if cancelled["value"]:
				_safeRemove(tempPath)
				tempPath = None
			else:
				result["path"] = tempPath
		except Exception as e:
			log.error("VLC add-on update download failed", exc_info=True)
			_safeRemove(tempPath)
			result["error"] = str(e)
		finally:
			wx.CallAfter(_finishDownload, progressDlg, result, cancelled, releaseInfo)

	threading.Thread(target=worker, daemon=True).start()


def _updateProgress(dlg, pct, cancelled):
	if not dlg:
		return
	try:
		keepGoing, _skip = dlg.Update(pct)
		if not keepGoing:
			cancelled["value"] = True
	except Exception:
		pass


def _pulseProgress(dlg, cancelled):
	if not dlg:
		return
	try:
		keepGoing, _skip = dlg.Pulse()
		if not keepGoing:
			cancelled["value"] = True
	except Exception:
		pass


def _safeRemove(path):
	if path and os.path.exists(path):
		try:
			os.remove(path)
		except Exception:
			pass


def _finishDownload(progressDlg, result, cancelled, releaseInfo):
	try:
		progressDlg.Destroy()
	except Exception:
		pass
	try:
		gui.mainFrame.postPopup()
	except Exception:
		pass

	if cancelled["value"]:
		return

	if result["error"] or not result["path"]:
		errMsg = result["error"] or _("Unknown download error.")
		res = gui.messageBox(
			# TRANSLATORS: Error message when add-on update download fails
			_(
				"Could not download the VLC Media Player add-on update.\n\n"
				"Error: {error}\n\n"
				"Would you like to open the GitHub Releases page in your browser instead?"
			).format(error=errMsg),
			# TRANSLATORS: Title of update error dialog
			_("Update Download Failed"),
			wx.YES_NO | wx.ICON_ERROR,
		)
		if res == wx.YES:
			webbrowser.open(releaseInfo.get("htmlUrl") or GITHUB_RELEASES_URL)
		return

	tempPath = result["path"]
	try:
		bundle = addonHandler.AddonBundle(tempPath)
		bundleName = (bundle.manifest.get("name") or "").strip()
		expectedName = getAddonName()
		allowedNames = {expectedName.lower(), "vlc-media-player", "vlc"}
		if bundleName and bundleName.lower() not in allowedNames:
			raise ValueError("Unexpected add-on bundle name: %s" % bundleName)

		# Mark currently installed version (and any legacy ArslanAnwarCom 'VLC' build) for removal before installing
		for addon in addonHandler.getAvailableAddons():
			if addon.isPendingRemove:
				continue
			if addon.name.lower() == bundleName.lower() or isLegacySelfAddon(addon):
				addon.requestRemove()

		addonHandler.installAddonBundle(bundle)
		ensureConfigSpec()
		config.conf["VLC"]["skippedVersion"] = ""
	except Exception as e:
		log.error("VLC add-on update installation failed", exc_info=True)
		gui.messageBox(
			# TRANSLATORS: Error message when installing the downloaded add-on fails
			_("Failed to install the downloaded update.\n\nError: %s") % str(e),
			# TRANSLATORS: Title of installation failure dialog
			_("Update Installation Failed"),
			wx.OK | wx.ICON_ERROR,
		)
		return
	finally:
		_safeRemove(tempPath)

	restartChoice = gui.messageBox(
		# TRANSLATORS: Prompt to restart NVDA after successfully installing an update
		_(
			"VLC Media Player add-on version %s has been installed.\n\n"
			"NVDA must restart for the update to take effect. Would you like to restart NVDA now?"
		) % releaseInfo["version"],
		# TRANSLATORS: Title of update complete dialog
		_("Update Installed"),
		wx.YES_NO | wx.ICON_INFORMATION,
	)
	if restartChoice == wx.YES:
		core.restart()


def _showUpdateDialog(currentVersion, releaseInfo):
	global _updateDialogOpen
	if _updateDialogOpen:
		return
	_updateDialogOpen = True
	try:
		gui.mainFrame.prePopup()
		try:
			dlg = UpdateAvailableDialog(gui.mainFrame, currentVersion, releaseInfo)
			try:
				choice = dlg.ShowModal()
			finally:
				dlg.Destroy()
		finally:
			gui.mainFrame.postPopup()

		if choice == wx.ID_YES:
			_downloadAndInstall(releaseInfo, currentVersion)
	finally:
		_updateDialogOpen = False


def _recordLastUpdateCheck(ts):
	try:
		ensureConfigSpec()
		config.conf["VLC"]["lastUpdateCheck"] = int(ts)
	except Exception:
		pass


def checkForUpdates(manual=False):
	"""Checks GitHub Releases in a background thread for a newer version of the add-on."""
	global _checkInProgress
	if globalVars.appArgs.secure:
		return

	ensureConfigSpec()
	if not manual and not config.conf["VLC"]["autoCheckUpdates"]:
		return

	with _checkLock:
		if _checkInProgress:
			if manual:
				wx.CallAfter(
					gui.messageBox,
					# TRANSLATORS: Message when an update check is already running
					_("An update check is already in progress."),
					_("VLC Media Player Add-on Updates"),
					wx.OK | wx.ICON_INFORMATION,
				)
			return
		_checkInProgress = True

	currentVersion = getCurrentVersion()

	def worker():
		global _checkInProgress
		try:
			releaseInfo = fetchLatestRelease(currentVersion)
			if releaseInfo is None:
				if manual:
					wx.CallAfter(
						gui.messageBox,
						# TRANSLATORS: Message when no releases exist yet on GitHub
						_("No releases are published yet. You are using version %s.") % currentVersion,
						_("VLC Media Player Add-on Updates"),
						wx.OK | wx.ICON_INFORMATION,
					)
				return

			wx.CallAfter(_recordLastUpdateCheck, int(time.time()))
			latestVersion = releaseInfo["version"]

			if not isNewerVersion(latestVersion, currentVersion):
				if manual:
					wx.CallAfter(
						gui.messageBox,
						# TRANSLATORS: Message when the installed add-on is already up to date
						_("You are already using the latest version of VLC Media Player add-on (%s).") % currentVersion,
						_("VLC Media Player Add-on Updates"),
						wx.OK | wx.ICON_INFORMATION,
					)
				return

			skippedVersion = (config.conf["VLC"]["skippedVersion"] or "").strip()
			if not manual and skippedVersion and normalizeVersionString(skippedVersion) == latestVersion:
				return

			wx.CallAfter(_showUpdateDialog, currentVersion, releaseInfo)
		except Exception as e:
			log.warning("VLC add-on update check failed: %s", e)
			if manual:
				wx.CallAfter(
					gui.messageBox,
					# TRANSLATORS: Error message when manual update check fails
					_("Could not check for updates right now.\n\nError: %s") % str(e),
					_("VLC Media Player Add-on Updates"),
					wx.OK | wx.ICON_ERROR,
				)
		finally:
			with _checkLock:
				_checkInProgress = False

	threading.Thread(target=worker, daemon=True).start()
