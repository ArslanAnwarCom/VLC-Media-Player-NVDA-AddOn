# -*- coding: UTF-8 -*-

# GlobalPlugin for VLC Media Player NVDA Add-on:
# - Registers the VLC Settings panel (always available in NVDA Settings)
# - Runs a background GitHub Releases update check shortly after NVDA starts
# - Exposes a manual "Check for VLC add-on updates" gesture in Input Gestures

import addonHandler
import config
import globalPluginHandler
import globalVars
import gui
from gui import guiHelper, settingsDialogs
try:
	from gui import NVDASettingsDialog
	from gui.settingsDialogs import SettingsPanel
except Exception:
	NVDASettingsDialog = None
	SettingsPanel = object
from scriptHandler import script
import wx

from .updater import checkForUpdates, ensureConfigSpec, getAddonName, isLegacySelfAddon

addonHandler.initTranslation()
ensureConfigSpec()


class VLCPanel(SettingsPanel):
	# TRANSLATORS: Settings panel title in NVDA Settings
	title = _("VLC Pro")

	def makeSettings(self, settingsSizer):
		ensureConfigSpec()
		sHelper = guiHelper.BoxSizerHelper(self, sizer=settingsSizer)

		# TRANSLATORS: Checkbox to toggle elapsed time and volume announcements in VLC
		self.reportTimeEnabled = sHelper.addItem(
			wx.CheckBox(self, label=_("Announce elapsed time and volume"))
		)
		self.reportTimeEnabled.SetValue(bool(config.conf["VLC"]["reportTimeWhenTrackSlips"]))

		# TRANSLATORS: Checkbox to toggle automatic update checks on NVDA startup
		self.autoCheckUpdates = sHelper.addItem(
			wx.CheckBox(self, label=_("Automatically check for updates when NVDA starts"))
		)
		self.autoCheckUpdates.SetValue(bool(config.conf["VLC"]["autoCheckUpdates"]))

		# TRANSLATORS: Button to manually check for VLC add-on updates on GitHub
		self.checkNowBtn = sHelper.addItem(
			wx.Button(self, label=_("Check for updates &now"))
		)
		self.checkNowBtn.Bind(wx.EVT_BUTTON, self.onCheckNow)

	def onCheckNow(self, evt):
		checkForUpdates(manual=True)

	def onSave(self):
		ensureConfigSpec()
		config.conf["VLC"]["reportTimeWhenTrackSlips"] = self.reportTimeEnabled.GetValue()
		config.conf["VLC"]["autoCheckUpdates"] = self.autoCheckUpdates.GetValue()


class GlobalPlugin(globalPluginHandler.GlobalPlugin):

	# TRANSLATORS: Category for VLC add-on gestures in NVDA Input Gestures
	scriptCategory = _("VLC Pro")

	def __init__(self, *args, **kwargs):
		super(GlobalPlugin, self).__init__(*args, **kwargs)
		ensureConfigSpec()
		self._startupTimer = None

		if getAddonName().lower() == "vlc-media-player":
			try:
				for addon in addonHandler.getAvailableAddons():
					if not addon.isPendingRemove and isLegacySelfAddon(addon):
						addon.requestRemove()
			except Exception:
				pass

		if NVDASettingsDialog is not None and hasattr(settingsDialogs, "SettingsPanel"):
			if not any(cls.__name__ == "VLCPanel" for cls in NVDASettingsDialog.categoryClasses):
				NVDASettingsDialog.categoryClasses.append(VLCPanel)

		if not globalVars.appArgs.secure and config.conf["VLC"]["autoCheckUpdates"]:
			# Wait 8 seconds after NVDA starts so startup remains responsive
			self._startupTimer = wx.CallLater(8000, self._runStartupUpdateCheck)

	def _runStartupUpdateCheck(self):
		self._startupTimer = None
		checkForUpdates(manual=False)

	def terminate(self):
		if self._startupTimer is not None:
			try:
				self._startupTimer.Stop()
			except Exception:
				pass
			self._startupTimer = None
		if NVDASettingsDialog is not None and hasattr(settingsDialogs, "SettingsPanel"):
			try:
				NVDASettingsDialog.categoryClasses.remove(VLCPanel)
			except ValueError:
				pass
		super(GlobalPlugin, self).terminate()

	@script(
		# TRANSLATORS: Description in Input Gestures for checking VLC add-on updates
		description=_("Check for VLC Media Player add-on updates")
	)
	def script_checkForUpdates(self, gesture):
		checkForUpdates(manual=True)
