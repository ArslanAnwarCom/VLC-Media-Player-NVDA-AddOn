# -*- coding: UTF-8 -*-

# Enhanced appModule for VLC Media Player 3.x
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.
# Enhancements (3-state loop, mute, recording, speed, hidden status bar fallback,
# window title on focus, and Ctrl+L playlist mode) by Arslan Anwar.

from .py3compatibility import *
from .playlistDrag import (
	HeldModifiers,
	KeyRepeatPause,
	focusRow,
	getFocusedRowIndex,
	getFreshPlaylistRows,
	getPlaylistRows,
	getRowCellsOnSameRow,
	getRowIndexForItem,
	getRowTitle,
	getRowTitleAndDuration,
	getTrackContainerForItem,
	isAtPlaylistEdge,
	isInSourcesSidebar,
	isPlaylistTrackContainer,
	isTracksTable,
	moveMultipleRows,
	sendPlainArrowKey,
)
from .goToTime import HOURS, MINUTES, SECONDS, TimeEntry
import appModuleHandler
import addonHandler
from NVDAObjects.IAccessible import IAccessible, getNVDAObjectFromEvent, qt
from NVDAObjects.behaviors import Dialog
import controlTypes
# controlTypes module compatibility with old versions of NVDA
if not hasattr(controlTypes, "Role"):
	setattr(controlTypes, "Role", type('Enum', (), dict(
	[(x.split("ROLE_")[1], getattr(controlTypes, x)) for x in dir(controlTypes) if x.startswith("ROLE_")])))
if not hasattr(controlTypes, "State"):
	setattr(controlTypes, "State", type('Enum', (), dict(
	[(x.split("STATE_")[1], getattr(controlTypes, x)) for x in dir(controlTypes) if x.startswith("STATE_")])))
# End of compatibility fixes
import api
import ctypes
from ctypes import wintypes
import winUser
import ui
import globalVars
from speech import speakObject, SpeechMode
import tones
import braille
import core
import queueHandler
from time import sleep, time
from scriptHandler import script
from keyboardHandler import KeyboardInputGesture
import textInfos
import re
import gui
import wx
import config
from gui import settingsDialogs
try:
	from gui import NVDASettingsDialog
	from gui.settingsDialogs import SettingsPanel
except Exception:
	SettingsPanel = object
import os.path
import appModules
appModules.__path__.insert(0, os.path.abspath(os.path.dirname(__file__)))
try:
	from .qtEditableText import QTEditableText, SpecialAlphanumeric
except Exception:
	from NVDAObjects.behaviors import EditableTextWithAutoSelectDetection as QTEditableText
	SpecialAlphanumeric = {}
appModules.__path__.pop(0)
from string import printable

addonHandler.initTranslation()

confspec = {
	"reportTimeWhenTrackSlips": "boolean(default=true)",
	"autoCheckUpdates": "boolean(default=true)",
	"lastUpdateCheck": "integer(default=0)",
	"skippedVersion": "string(default='')",
}
if 'VLC' not in config.conf.spec:
	config.conf.spec['VLC'] = dict(confspec)
else:
	for _k, _v in confspec.items():
		if _k not in config.conf.spec['VLC']:
			config.conf.spec['VLC'][_k] = _v

# 3-state VLC loop mode constants
LOOP_NONE = 0
LOOP_ALL = 1
LOOP_ONE = 2

# Window class (without its style suffix) of VLC's Go to Time dialog
GO_TO_TIME_WINDOW_CLASS = u"Qt5QWindowTool"

# Win32 constants for fullscreen window detection
_GWL_STYLE = -16
_WS_CAPTION = 0x00C00000
_MONITOR_DEFAULTTONEAREST = 2


class _MONITORINFO(ctypes.Structure):
	_fields_ = [
		("cbSize", wintypes.DWORD),
		("rcMonitor", wintypes.RECT),
		("rcWork", wintypes.RECT),
		("dwFlags", wintypes.DWORD),
	]


# IMPORTANT: Use a private user32 instance, never ctypes.windll.user32, when declaring argtypes.
# ctypes.windll.user32 is shared with NVDA itself. In NVDA 2025.3 and earlier, winUser passes a c_int to
# GetWindowThreadProcessId, so a DWORD pointer declared there makes every NVDA event fail and NVDA go silent.
_user32 = ctypes.WinDLL("user32")
_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowVisible.restype = wintypes.BOOL
_user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongW.restype = ctypes.c_long
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
_user32.MonitorFromWindow.restype = wintypes.HMONITOR
_user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
_user32.GetMonitorInfoW.restype = wintypes.BOOL
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL


def isHwndFullscreen(hwnd):
	"""Returns True when a visible top-level window covers its entire monitor without a title bar."""
	if not hwnd:
		return False
	try:
		if not _user32.IsWindowVisible(hwnd):
			return False
		style = _user32.GetWindowLongW(hwnd, _GWL_STYLE)
		if (style & _WS_CAPTION) == _WS_CAPTION:
			return False
		wRect = wintypes.RECT()
		if not _user32.GetWindowRect(hwnd, ctypes.byref(wRect)):
			return False
		if (wRect.right - wRect.left) <= 0 or (wRect.bottom - wRect.top) <= 0:
			return False
		hMon = _user32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST)
		if not hMon:
			return False
		mi = _MONITORINFO()
		mi.cbSize = ctypes.sizeof(_MONITORINFO)
		if not _user32.GetMonitorInfoW(hMon, ctypes.byref(mi)):
			return False
		mRect = mi.rcMonitor
		return (
			wRect.left <= mRect.left + 2
			and wRect.top <= mRect.top + 2
			and wRect.right >= mRect.right - 2
			and wRect.bottom >= mRect.bottom - 2
		)
	except Exception:
		return False


def findProcessFullscreenHwnd(pid):
	"""Returns the HWND of any visible fullscreen top-level window belonging to pid, or 0."""
	if not pid:
		return 0
	found = [0]

	def _enumCb(hwnd, lParam):
		procId = wintypes.DWORD()
		_user32.GetWindowThreadProcessId(hwnd, ctypes.byref(procId))
		if procId.value == pid and isHwndFullscreen(hwnd):
			found[0] = hwnd
			return False
		return True

	try:
		cb = _WNDENUMPROC(_enumCb)
		_user32.EnumWindows(cb, 0)
	except Exception:
		pass
	return found[0]


def isProcessFullscreen(pid):
	"""Returns True if any visible top-level window belonging to pid is currently fullscreen."""
	return bool(findProcessFullscreenHwnd(pid))


def stripHtmlTags(text):
	"""Removes <style>...</style> blocks and HTML tags from VLC Qt5 descriptions."""
	if not text or "<" not in text:
		return text
	cleaned = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.IGNORECASE | re.DOTALL)
	cleaned = re.sub(r"<[^>]+>", " ", cleaned)
	cleaned = cleaned.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", "\"")
	return re.sub(r"\s+", " ", cleaned).strip()


def isSpeedString(text):
	"""Returns True when text matches a VLC playback speed string like '1.00x' or '1.25x'."""
	if not text:
		return False
	clean = text.strip().lower()
	return len(clean) >= 2 and clean.endswith("x") and clean[:-1].replace(".", "").isdigit()


def formatSpeedMessage(speed):
	"""Formats speed readout, announcing 'Normal speed: 1.00x' for 1.00x."""
	s = (speed or "1.00x").strip()
	if s.lower() in ("1.00x", "1.0x", "1x"):
		# TRANSLATORS: Message when playback speed is reset to normal (1.00x)
		return _("Normal speed: %s") % s
	# TRANSLATORS: Message when playback speed changes
	return _("Speed: %s") % s


class AppModule(appModuleHandler.AppModule):

	# TRANSLATORS: category for VLC input gestures
	scriptCategory = _("VLC Pro")

	speechOnDemand = {"speakOnDemand": True} if hasattr(SpeechMode, "onDemand") else {}

	def __init__(self, *args, **kwargs):
		super(AppModule, self).__init__(*args, **kwargs)
		self.tpItemIndex = 100
		self.anchoredPlaylist = False
		#: Until this time, focus events come from Control+L opening the playlist, which was already announced
		self._playlistOpeningUntil = 0.0
		#: Until this time, focus events come from moving a track with Control+Shift, which was already announced
		self._trackMovedUntil = 0.0
		self._moveKeyRepeat = KeyRepeatPause()
		self._isRecording = False
		self._isMuted = False
		self._isFullscreen = False
		self._loopMode = LOOP_NONE
		self._lastLoopTime = 0.0
		self._lastShuffleState = False
		self._lastShuffleTime = 0.0
		self._lastMuteTime = 0.0
		self._lastSpeed = "1.00x"
		self._timeLayerUntil = 0.0
		#: Time being entered in the Go to Time dialog, or None when that dialog is closed
		self._goToTime = None
		self._plSelectedRows = set()
		self._plSelectionAnchor = None
		self._plCutRows = []
		self._plCutNames = []
		self._plTreeHwnd = 0
		self.embeddedWindows = {
			# TRANSLATORS: Window or panel that contains the playlist when it is inside main window
			u'PlaylistWidgetClassWindow': _("Playlist")
		}
		if not hasattr(settingsDialogs, 'SettingsPanel'):
			self.prefsMenu = gui.mainFrame.sysTrayIcon.preferencesMenu
			# TRANSLATORS: The configuration option in NVDA Preferences menu
			self.VLCSettingsItem = self.prefsMenu.Append(wx.ID_ANY, u"VLC...", _("Change VLC appModule settings"))
			gui.mainFrame.sysTrayIcon.Bind(wx.EVT_MENU, self.onVLCMenu, self.VLCSettingsItem)

	def terminate(self):
		self._moveKeyRepeat.terminate()
		try:
			if not hasattr(settingsDialogs, 'SettingsPanel'):
				self.prefsMenu.RemoveItem(self.VLCSettingsItem)
		except Exception:
			pass

	def isPlaylistOpening(self):
		return time() < self._playlistOpeningUntil

	def resetPlaylistSelection(self):
		self._plSelectedRows.clear()
		self._plSelectionAnchor = None
		self._plCutRows = []
		self._plCutNames = []
		self._plTreeHwnd = 0

	def onVLCMenu(self, evt):
		gui.mainFrame._popupSettingsDialog(VLCSettings)

	def chooseNVDAObjectOverlayClasses(self, obj, clsList):
		if obj.role == controlTypes.Role.APPLICATION:
			obj.parent = api.getDesktopObject()
			clsList.insert(0, VLC_application)
		if obj.windowClassName == u'Qt5QWindowIcon':
			if obj.role == controlTypes.Role.BORDER or obj.role == controlTypes.Role.PANE:
				if obj.childCount == 3:
					if obj.lastChild and obj.lastChild.role == controlTypes.Role.STATICTEXT:
						obj.role = controlTypes.Role.STATUSBAR
						clsList.insert(0, VLC_StatusBar)
					elif (
						obj.lastChild
						and obj.lastChild.firstChild
						and obj.lastChild.firstChild.firstChild
						and obj.lastChild.firstChild.firstChild.role == controlTypes.Role.MENUBUTTON
					):
						obj.role = controlTypes.Role.PANEL
						# TRANSLATORS: Title of the panel that contains the playlist when it is inside main window
						obj.name = _("Playlist")
						obj.isPresentableFocusAncestor = False
						clsList.insert(0, VLC_AnchoredPlaylist)
				else:
					obj.role = controlTypes.Role.LAYEREDPANE
					if obj.windowText in self.embeddedWindows:
						obj.name = self.embeddedWindows[obj.windowText]
					elif api.getForegroundObject() and api.getForegroundObject().name and obj.windowText != api.getForegroundObject().name:
						obj.description = obj.windowText
					clsList.insert(0, VLC_pane)
			elif obj.role == controlTypes.Role.WINDOW:
				if obj.firstChild and obj.firstChild.role == controlTypes.Role.MENUBAR:
					clsList.insert(0, VLC_mainWindow)
				elif obj.windowStyle == 1442840576:
					if obj.windowText in self.embeddedWindows:
						obj.name = self.embeddedWindows[obj.windowText]
						obj.isPresentableFocusAncestor = True
					else:
						obj.description = obj.windowText
					clsList.insert(0, VLC_EmbeddedWindow)
			elif obj.windowStyle == -1764884480 and obj.isFocusable:
				try:
					container = obj.container.container.container.container
				except AttributeError:
					pass
				else:
					if container and container.name and container.role == controlTypes.Role.LAYEREDPANE:
						if obj.previous and obj.previous.role == controlTypes.Role.STATICTEXT:
							obj.name = obj.previous.name
						clsList.insert(0, VLC_mediaInfo)
		if obj.role == controlTypes.Role.SPINBUTTON:
			# The time field of the Go to Time dialog is the only one in a tool window that exposes no value.
			if (obj.windowClassName or "").startswith(GO_TO_TIME_WINDOW_CLASS) and not obj.value:
				clsList.insert(0, VLC_goToTimeField)
			else:
				clsList.insert(0, VLC_spinButton)
		elif (
			obj.role == controlTypes.Role.BUTTON
			and self._goToTime
			and obj.windowHandle == self._goToTime.hwnd
			and obj.description
		):
			# Only the reset button has a tooltip, which is its description
			clsList.insert(0, VLC_goToTimeResetButton)
		if obj.role == controlTypes.Role.DIALOG and (obj.windowClassName == u'Qt5QWindowToolSaveBits' or obj.windowClassName == u'Qt5QWindowIcon'):
			clsList.insert(0, VLC_Dialog)
		# IMPORTANT: Never access obj.children or obj.parent.children inside chooseNVDAObjectOverlayClasses
		# (doing so causes infinite TREEVIEW <-> TREEVIEWITEM recursion and freezes NVDA!).
		if obj.role in (
			controlTypes.Role.TREEVIEWITEM,
			controlTypes.Role.LISTITEM,
			controlTypes.Role.TABLECELL,
			controlTypes.Role.TABLEROW,
		):
			clsList.insert(0, VLC_PlaylistTrackItem)
		elif obj.role in (controlTypes.Role.TREEVIEW, controlTypes.Role.LIST, controlTypes.Role.TABLE):
			clsList.insert(0, VLC_PlaylistTree)
		elif obj.role == controlTypes.Role.SPLITBUTTON:
			clsList.insert(0, VLC_Splitter)
		if obj.role == controlTypes.Role.EDITABLETEXT and obj.parent.__class__ == VLC_pane:
			clsList.insert(0, VLC_EditableText)

	def event_foreground(self, obj, nextHandler):
		appWindow = api.getForegroundObject().parent
		if appWindow and appWindow.role == controlTypes.Role.APPLICATION:
			api.setFocusObject(appWindow)
		nextHandler()

	def event_gainFocus(self, obj, nextHandler):
		if (
			self._goToTime
			and obj.windowHandle != self._goToTime.hwnd
			and not winUser.isWindowVisible(self._goToTime.hwnd)
		):
			# The Go to Time dialog was closed. It starts from the playback time when it opens again.
			self._goToTime = None
		if obj.role == controlTypes.Role.MENUBAR and hasattr(obj.parent, "playbackControls"):
			api.setFocusObject(obj.parent)
		elif (
			(obj.role == controlTypes.Role.MENUITEM and obj.parent and obj.parent.parent and obj.parent.parent.windowClassName == u'#32768')
			or (obj.role == controlTypes.Role.POPUPMENU and obj.parent and obj.parent.windowClassName == u'#32768')
		):
			api.setFocusObject(obj)
		if controlTypes.State.INVISIBLE in obj.states:
			fg = api.getForegroundObject()
			if fg:
				fg.setFocus()
		elif obj.description and "<html" in obj.description.lower():
			obj.description = stripHtmlTags(obj.description)
		nextHandler()

	def event_becomeNavigatorObject(self, obj, nextHandler, *args, **kwargs):
		if obj.description and "<html" in obj.description.lower():
			obj.description = stripHtmlTags(obj.description)
		nextHandler()

	def event_stateChange(self, obj, nextHandler):
		try:
			name = obj.name or obj.description
			if name:
				cleanName = name.replace("&", "").split("\t")[0].strip()
				if cleanName.lower() in ("record", _("Record").lower()) and obj.role in (
					controlTypes.Role.MENUITEM,
					controlTypes.Role.CHECKBOX,
					controlTypes.Role.BUTTON,
					controlTypes.Role.TOGGLEBUTTON,
				):
					isRecording = (
						controlTypes.State.CHECKED in obj.states
						or controlTypes.State.PRESSED in obj.states
					)
					if isRecording != self._isRecording:
						self._isRecording = isRecording
						if isRecording:
							# TRANSLATORS: Message when recording starts
							ui.message(_("Recording started"))
						else:
							# TRANSLATORS: Message when recording stops
							ui.message(_("Recording stopped"))
		except Exception:
			pass
		nextHandler()

	def event_nameChange(self, obj, nextHandler):
		try:
			name = obj.name
			if name and obj.parent and obj.parent.role == controlTypes.Role.STATUSBAR:
				if isSpeedString(name):
					nameClean = name.strip().lower()
					if nameClean != self._lastSpeed:
						self._lastSpeed = nameClean
						ui.message(formatSpeedMessage(name))
		except Exception:
			pass
		nextHandler()

	def script_controlPaneToForeground(self, gesture):
		obj = api.getForegroundObject()
		if hasattr(obj, "playbackControls"):
			api.setFocusObject(obj)
			obj.moveToItem(self.tpItemIndex)
			tones.beep(1200, 30)
		else:
			tones.beep(200, 30)
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_controlPaneToForeground.__doc__ = _("Use it in the main window if tabulating between playback controls stopped working. It'll tries to bring the focus to the playback control pane to get it to work again.")

	def script_toggleVerbosity(self, gesture):
		if config.conf['VLC']['reportTimeWhenTrackSlips']:
			config.conf['VLC']['reportTimeWhenTrackSlips'] = False
			# TRANSLATORS: Message when elapsed time and volume announcements are disabled
			ui.message(_("Announce elapsed time and volume off"))
		else:
			config.conf['VLC']['reportTimeWhenTrackSlips'] = True
			# TRANSLATORS: Message when elapsed time and volume announcements are enabled
			ui.message(_("Announce elapsed time and volume on"))
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_toggleVerbosity.__doc__ = _("Toggle verbosity: if enabled, it will announce the elapsed time and volume")

	def _getFullscreenHwnd(self, hintHwnd=None, allowEnum=True):
		"""Fast Win32-only lookup for VLC's active fullscreen HWND (0 if not fullscreen)."""
		try:
			hwnd = hintHwnd or winUser.getForegroundWindow()
			if hwnd and isHwndFullscreen(hwnd):
				return hwnd
			fgHwnd = winUser.getForegroundWindow()
			if fgHwnd and fgHwnd != hwnd and isHwndFullscreen(fgHwnd):
				return fgHwnd
		except Exception:
			pass
		if allowEnum:
			return findProcessFullscreenHwnd(self.processID)
		return 0

	def isVlcFullscreen(self, hintHwnd=None):
		"""Fast Win32-only check for whether VLC currently has a fullscreen window active."""
		return bool(self._getFullscreenHwnd(hintHwnd, allowEnum=True))

	def _waitForFullscreenChange(self, wasFullscreen, watchHwnd=None, timeout=0.15):
		"""Polls rapidly (10ms ticks, direct Win32 HWND check — no MSAA or EnumWindows in loop)."""
		deadline = time() + timeout
		while time() < deadline:
			sleep(0.01)
			now = bool(self._getFullscreenHwnd(watchHwnd, allowEnum=False))
			if now != wasFullscreen:
				return now
		return bool(self._getFullscreenHwnd(watchHwnd, allowEnum=True))

	def _shouldBypassPlaybackHotkeys(self, wasFullscreen=False):
		"""Fast check: returns True when focus is in a text box, menu, dialog, or anchored playlist."""
		if wasFullscreen:
			return False
		focused = api.getFocusObject()
		if focused and focused.role in (
			controlTypes.Role.EDITABLETEXT,
			controlTypes.Role.DOCUMENT,
			controlTypes.Role.COMBOBOX,
			controlTypes.Role.MENUITEM,
			controlTypes.Role.POPUPMENU,
			controlTypes.Role.LISTITEM,
			controlTypes.Role.TREEVIEWITEM,
		):
			return True
		if self.anchoredPlaylist:
			return True
		fg = api.getForegroundObject()
		if fg and (fg.role == controlTypes.Role.DIALOG or isinstance(fg, VLC_Dialog)):
			return True
		return False

	def script_toggleFullscreen(self, gesture):
		fgHwnd = winUser.getForegroundWindow()
		fsHwnd = self._getFullscreenHwnd(fgHwnd, allowEnum=True)
		wasFullscreen = bool(fsHwnd)
		if self._shouldBypassPlaybackHotkeys(wasFullscreen):
			gesture.send()
			return
		# Fast-path: pressing F (not F11) when no media is loaded can never enter video fullscreen
		mainKey = getattr(gesture, "mainKeyName", "").lower()
		if not wasFullscreen and mainKey == "f":
			fg = api.getForegroundObject()
			if fg and hasattr(fg, "getTrackTitle") and not fg.getTrackTitle():
				gesture.send()
				self._isFullscreen = False
				# TRANSLATORS: Announced when pressing F while no video is playing and fullscreen cannot activate
				ui.message(_("Full screen not available"))
				return
		gesture.send()
		isNowFullscreen = self._waitForFullscreenChange(wasFullscreen, fsHwnd or fgHwnd)
		self._isFullscreen = isNowFullscreen
		if not wasFullscreen and isNowFullscreen:
			# TRANSLATORS: Announced when VLC enters fullscreen mode
			ui.message(_("Full Screen is shown"))
		elif wasFullscreen and not isNowFullscreen:
			# TRANSLATORS: Announced when VLC exits fullscreen mode
			ui.message(_("Exited full screen"))
		elif not wasFullscreen and not isNowFullscreen:
			# TRANSLATORS: Announced when pressing F while no video is playing and fullscreen cannot activate
			ui.message(_("Full screen not available"))
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_toggleFullscreen.__doc__ = _("Toggles full screen mode and announces when full screen is shown, exited, or unavailable.")

	def script_stopPlayback(self, gesture):
		fgHwnd = winUser.getForegroundWindow()
		wasFullscreen = bool(self._getFullscreenHwnd(fgHwnd, allowEnum=True))
		if self._shouldBypassPlaybackHotkeys(wasFullscreen):
			gesture.send()
			return
		hasActive = wasFullscreen
		if not hasActive:
			fg = api.getForegroundObject()
			if fg:
				try:
					if hasattr(fg, "isPlaying") and fg.isPlaying():
						hasActive = True
					elif hasattr(fg, "getRawTime"):
						rawTime = fg.getRawTime()
						if any(ch.isdigit() for ch in rawTime):
							hasActive = True
				except Exception:
					pass
		gesture.send()
		self._isFullscreen = False
		self._isRecording = False
		if hasActive:
			# TRANSLATORS: Announced when VLC playback is stopped via S or Stop button
			ui.message(_("Stopped"))
		else:
			# TRANSLATORS: Announced when pressing S while VLC is already stopped
			ui.message(_("Already stopped"))
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_stopPlayback.__doc__ = _("Stops playback and announces Stopped or Already stopped.")

	def script_leaveMenu(self, gesture):
		if time() <= self._timeLayerUntil:
			self._timeLayerUntil = 0.0
			return
		if self._plCutRows:
			self._plCutRows = []
			self._plCutNames = []
			# TRANSLATORS: Announced when Escape cancels a pending playlist cut operation
			ui.message(_("Cut cancelled"))
			return
		focused = api.getFocusObject()
		if self._plSelectedRows and getTrackContainerForItem(focused) is not None:
			self._plSelectedRows.clear()
			self._plSelectionAnchor = None
			# TRANSLATORS: Announced when Escape clears playlist multi-selection
			ui.message(_("Selection cleared"))
			return
		fgHwnd = winUser.getForegroundWindow()
		fsHwnd = self._getFullscreenHwnd(fgHwnd, allowEnum=True)
		wasFullscreen = bool(fsHwnd)
		gesture.send()
		if wasFullscreen:
			isNowFullscreen = self._waitForFullscreenChange(True, fsHwnd)
			if not isNowFullscreen:
				self._isFullscreen = False
				# TRANSLATORS: Announced when VLC exits fullscreen mode
				ui.message(_("Exited full screen"))
				return
		fg = api.getForegroundObject()
		focused = api.getFocusObject()
		# A menuitem from VLC_mainWindow that should let go the focus but keeps it
		if (
			hasattr(fg, "playbackControls")
			and focused.role == controlTypes.Role.MENUITEM
			and controlTypes.State.FOCUSED not in focused.states
		):
			# If it is an item in a submenu
			if (
				focused.parent
				and focused.parent.role == controlTypes.Role.POPUPMENU
				and focused.parent.parent
				and focused.parent.parent.role == controlTypes.Role.MENUITEM
				and focused.simpleParent
				and focused.simpleParent.simpleParent
				and focused.simpleParent.simpleParent.role != controlTypes.Role.MENUBAR
			):
				api.setFocusObject(focused.simpleParent)
				focused.simpleParent.reportFocus()
			else:
				api.setFocusObject(fg)
				if fg.name:
					ui.message(fg.name)

	def script_toggleRecord(self, gesture):
		focused = api.getFocusObject()
		if focused and focused.role == controlTypes.Role.EDITABLETEXT:
			gesture.send()
			return
		gesture.send()
		self._isRecording = not self._isRecording
		if self._isRecording:
			# TRANSLATORS: Message when recording starts
			ui.message(_("Recording started"))
		else:
			# TRANSLATORS: Message when recording stops
			ui.message(_("Recording stopped"))
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_toggleRecord.__doc__ = _("Toggles recording and announces the state change.")

	def script_togglePlaylist(self, gesture):
		focused = api.getFocusObject()
		if focused and focused.role == controlTypes.Role.EDITABLETEXT:
			gesture.send()
			return
		fg = api.getForegroundObject()
		wasOpen = hasattr(fg, "isAnchoredPlaylistOpen") and fg.isAnchoredPlaylistOpen(forceCheck=True)
		gesture.send()
		sleep(0.2)
		if hasattr(fg, "isAnchoredPlaylistOpen"):
			if fg.isAnchoredPlaylistOpen(forceCheck=True):
				self.anchoredPlaylist = True
				# TRANSLATORS: Announced when VLC anchored playlist is opened
				ui.message(_("Playlist opened"))
				# If focus stayed stuck on the main window, move into the playlist target
				curFocus = api.getFocusObject()
				if curFocus == fg or (curFocus and curFocus.role == controlTypes.Role.WINDOW):
					target = fg.anchoredPlaylist
					if target:
						try:
							if not target.setFocus():
								api.setNavigatorObject(target)
								api.moveMouseToNVDAObject(target)
								fg.mouseClick()
						except Exception:
							pass
				self._playlistOpeningUntil = time() + 1.0
			elif wasOpen:
				self._playlistOpeningUntil = 0.0
				self.resetPlaylistSelection()
				# VLC sends no focus event here, so NVDA would stay on a track of the hidden playlist
				api.setFocusObject(fg)
				# TRANSLATORS: Announced when VLC anchored playlist is closed
				ui.message(_("Playlist closed"))
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_togglePlaylist.__doc__ = _("Toggles VLC Playlist view and announces whether it opened or closed.")

	def _getPlaylistContext(self):
		"""Returns (tree, rows, currentIdx, inSidebar) for the currently focused object."""
		focused = api.getFocusObject()
		if not focused or focused.role in (
			controlTypes.Role.EDITABLETEXT,
			controlTypes.Role.DOCUMENT,
			controlTypes.Role.COMBOBOX,
			controlTypes.Role.MENUITEM,
			controlTypes.Role.POPUPMENU,
		):
			return (None, [], -1, False)
		if isInSourcesSidebar(focused):
			return (None, [], -1, True)
		tree = getTrackContainerForItem(focused)
		if not tree:
			return (None, [], -1, False)
		hwnd = getattr(tree, "windowHandle", 0) or 0
		if hwnd and self._plTreeHwnd and hwnd != self._plTreeHwnd:
			self.resetPlaylistSelection()
		if hwnd:
			self._plTreeHwnd = hwnd
		rows = getPlaylistRows(tree, focusedItem=focused)
		idx = getRowIndexForItem(tree, focused, rows) if rows else -1
		return (tree, rows, idx, False)

	def script_playlistToggleSelect(self, gesture):
		tree, rows, idx, inSidebar = self._getPlaylistContext()
		if inSidebar:
			ui.message(_("Move to the playlist tracks list to select tracks"))
			return
		if not tree:
			if self.anchoredPlaylist:
				focused = api.getFocusObject()
				try:
					from logHandler import log
					log.info(
						"VLC playlist Ctrl+Space: focus role=%r name=%r parentRole=%r",
						getattr(focused, "role", None),
						getattr(focused, "name", None),
						getattr(getattr(focused, "parent", None), "role", None),
					)
				except Exception:
					pass
				ui.message(_("Focus the playlist tracks list first"))
				return
			gesture.send()
			return
		if idx < 0 or idx >= len(rows):
			ui.message(_("No track focused"))
			return
		title, _dur = getRowTitleAndDuration(rows[idx])
		sel = self._plSelectedRows
		if idx in sel:
			sel.remove(idx)
			count = len(sel)
			if count > 1:
				ui.message(_("Unselected {title}, {count} items selected").format(title=title, count=count))
			elif count == 1:
				ui.message(_("Unselected {title}, 1 item selected").format(title=title))
			else:
				ui.message(_("Unselected {title}").format(title=title))
		else:
			sel.add(idx)
			self._plSelectionAnchor = idx
			count = len(sel)
			if count > 1:
				ui.message(_("Selected {title}, {count} items selected").format(title=title, count=count))
			else:
				ui.message(_("Selected {title}").format(title=title))
	script_playlistToggleSelect.__doc__ = _("Toggles selection of the focused track in the VLC playlist.")

	def reportPlaylistEdge(self, down):
		if down:
			# TRANSLATORS: Announced when pressing down arrow on the last track of the playlist
			ui.message(_("End of playlist"))
		else:
			# TRANSLATORS: Announced when pressing up arrow on the first track of the playlist
			ui.message(_("Beginning of playlist"))

	def movePlaylistFocus(self, item, down, sendKey):
		"""Sends an arrow key to the playlist, except on the last or first track, where VLC would change the volume."""
		atEdge = isAtPlaylistEdge(item, down)
		if atEdge:
			self.reportPlaylistEdge(down)
			return
		if atEdge is False:
			sendKey()
			return
		# Other lists, such as the sources: VLC changes the volume at their ends, so report it when that happens
		fg = api.getForegroundObject()
		before = self._getVolumeText(fg)
		sendKey()
		if before:
			core.callLater(120, self._reportVolumeIfChanged, fg, before)

	def _getVolumeText(self, mainWindow):
		if not hasattr(mainWindow, "reportVolume"):
			return ""
		try:
			display = mainWindow.volumeDisplay
			return str(display.value or "").strip() if display else ""
		except Exception:
			return ""

	def _reportVolumeIfChanged(self, mainWindow, before):
		after = self._getVolumeText(mainWindow)
		if after and after != before:
			mainWindow.reportVolume()

	def script_playlistSelectDown(self, gesture):
		tree, rows, idx, inSidebar = self._getPlaylistContext()
		if not tree or inSidebar:
			gesture.send()
			return
		if not rows:
			sendPlainArrowKey(down=True)
			return
		if idx >= 0:
			if self._plSelectionAnchor is None:
				self._plSelectionAnchor = idx
			self._plSelectedRows.add(idx)
		nextIdx = idx + 1
		if idx >= 0 and nextIdx >= len(rows):
			self.reportPlaylistEdge(down=True)
			return
		sendPlainArrowKey(down=True)
		if 0 <= nextIdx < len(rows):
			self._plSelectedRows.add(nextIdx)
			title, _dur = getRowTitleAndDuration(rows[nextIdx])
			ui.message(_("Selected {title}, {count} selected").format(title=title, count=len(self._plSelectedRows)))
	script_playlistSelectDown.__doc__ = _("Selects the next track in the VLC playlist.")

	def script_playlistSelectUp(self, gesture):
		tree, rows, idx, inSidebar = self._getPlaylistContext()
		if not tree or inSidebar:
			gesture.send()
			return
		if not rows:
			sendPlainArrowKey(down=False)
			return
		if idx >= 0:
			if self._plSelectionAnchor is None:
				self._plSelectionAnchor = idx
			self._plSelectedRows.add(idx)
		nextIdx = idx - 1
		if idx == 0:
			self.reportPlaylistEdge(down=False)
			return
		sendPlainArrowKey(down=False)
		if 0 <= nextIdx < len(rows):
			self._plSelectedRows.add(nextIdx)
			title, _dur = getRowTitleAndDuration(rows[nextIdx])
			ui.message(_("Selected {title}, {count} selected").format(title=title, count=len(self._plSelectedRows)))
	script_playlistSelectUp.__doc__ = _("Selects the previous track in the VLC playlist.")

	def script_playlistSelectAll(self, gesture):
		tree, rows, _idx, inSidebar = self._getPlaylistContext()
		if not tree or inSidebar:
			gesture.send()
			return
		if not rows:
			ui.message(_("Playlist is empty"))
			return
		self._plSelectedRows = set(range(len(rows)))
		self._plSelectionAnchor = 0
		ui.message(_("Selected all %d items") % len(rows))
	script_playlistSelectAll.__doc__ = _("Selects all tracks in the VLC playlist.")

	def script_playlistCut(self, gesture):
		tree, rows, idx, inSidebar = self._getPlaylistContext()
		if inSidebar:
			ui.message(_("Move to the playlist tracks list to cut tracks"))
			return
		if not tree:
			if self.anchoredPlaylist and "shift" in getattr(gesture, "modifierNames", ()):
				ui.message(_("Focus the playlist tracks list first"))
				return
			gesture.send()
			return
		if not rows:
			ui.message(_("Playlist is empty"))
			return
		validSel = sorted(r for r in self._plSelectedRows if 0 <= r < len(rows))
		if validSel:
			cutRows = validSel
		elif 0 <= idx < len(rows):
			cutRows = [idx]
		else:
			ui.message(_("No track focused"))
			return
		cutNames = [getRowTitleAndDuration(rows[r])[0] for r in cutRows]
		self._plCutRows = cutRows
		self._plCutNames = cutNames
		if len(cutRows) == 1:
			# TRANSLATORS: Announced when cutting a single playlist track to move
			ui.message(_("Cut %s, ready to move") % (cutNames[0] or _("1 item")))
		else:
			# TRANSLATORS: Announced when cutting multiple playlist tracks to move
			ui.message(_("Cut %d items, ready to move") % len(cutRows))
	script_playlistCut.__doc__ = _("Cuts selected playlist track(s) so they can be moved.")

	def _pastePlaylistCut(self, placeAfter=False, explicitKey=False):
		cutRows = list(self._plCutRows)
		cutNames = list(self._plCutNames)
		tree, rows, targetIdx, inSidebar = self._getPlaylistContext()
		if inSidebar:
			if explicitKey or cutRows:
				ui.message(_("Move to the playlist tracks list to paste tracks"))
				return True
			return False
		if not tree:
			return False
		if not cutRows:
			if explicitKey:
				ui.message(_("Nothing cut to paste"))
				return True
			# Plain Ctrl+V with nothing cut -> pass through to VLC's Open URL shortcut
			return False
		if not rows or targetIdx < 0:
			ui.message(_("Cannot paste here"))
			return True
		validCut = [r for r in cutRows if 0 <= r < len(rows)]
		if not validCut:
			self._plCutRows = []
			self._plCutNames = []
			ui.message(_("Cut items are no longer available"))
			return True

		targetTitle, _targetDur = getRowTitleAndDuration(rows[targetIdx])
		movedCount, focusRow, failedCount = moveMultipleRows(tree, validCut, targetIdx, placeAfter=placeAfter)
		self._plCutRows = []
		self._plCutNames = []
		self._plSelectedRows.clear()
		self._plSelectionAnchor = None

		if failedCount:
			# TRANSLATORS: Announced when VLC did not move every cut playlist track to its new place
			ui.message(_("Move not completed, {count} not moved. Check the playlist order").format(count=failedCount))
			return True

		if movedCount <= 0:
			ui.message(_("Already in position, no items moved"))
			return True

		try:
			newRows = getFreshPlaylistRows(tree)
			if 0 <= focusRow < len(newRows):
				newRows[focusRow].setFocus()
		except Exception:
			pass

		itemLabel = (cutNames[0] if cutNames and cutNames[0] else _("1 item")) if movedCount == 1 else _("%d items") % movedCount
		if placeAfter:
			if targetTitle:
				# TRANSLATORS: Announced after moving track(s) below the focused destination track
				ui.message(_("Moved {items} below {target}").format(items=itemLabel, target=targetTitle))
			else:
				ui.message(_("Moved {items} below the focused item").format(items=itemLabel))
		else:
			if targetTitle:
				# TRANSLATORS: Announced after moving track(s) above the focused destination track
				ui.message(_("Moved {items} above {target}").format(items=itemLabel, target=targetTitle))
			else:
				ui.message(_("Moved {items} above the focused item").format(items=itemLabel))
		return True

	def script_playlistPasteBefore(self, gesture):
		if not self._pastePlaylistCut(placeAfter=False, explicitKey=False):
			gesture.send()
	script_playlistPasteBefore.__doc__ = _("Moves cut playlist track(s) above the focused track (passes Ctrl+V to VLC Open URL when nothing is cut).")

	def script_playlistPasteBeforeExplicit(self, gesture):
		if not self._pastePlaylistCut(placeAfter=False, explicitKey=True):
			gesture.send()
	script_playlistPasteBeforeExplicit.__doc__ = _("Moves cut playlist track(s) above the focused track.")

	def script_playlistPasteAfter(self, gesture):
		if not self._pastePlaylistCut(placeAfter=True, explicitKey=True):
			gesture.send()
	script_playlistPasteAfter.__doc__ = _("Moves cut playlist track(s) below the focused track.")

	def reportTrackMove(self, text):
		"""Announces the result of a move, after NVDA has handled the Control and Shift keys that were pressed again.

		NVDA silences speech when Control is pressed, so a message spoken straight away would be cut off.
		"""
		core.callLater(30, queueHandler.queueFunction, queueHandler.eventQueue, ui.message, text)

	def moveFocusedTrack(self, where):
		"""Moves only the focused track: where is "up", "down", "first" or "last"."""
		# Long enough for any move. It is shortened when the result is announced.
		self._moveKeyRepeat.pause(60)
		try:
			self._moveFocusedTrack(where)
		finally:
			self._moveKeyRepeat.pause(1.2)

	def _moveFocusedTrack(self, where):
		tree = getTrackContainerForItem(api.getFocusObject())
		if not isTracksTable(tree):
			# NVDA's focus can still be on the sources list while VLC's focus is already on the tracks
			tree = getattr(api.getForegroundObject(), "anchoredPlaylist", None)
			if not isTracksTable(tree):
				ui.message(_("Focus the playlist tracks list first"))
				return
		rows = getFreshPlaylistRows(tree)
		if not rows:
			ui.message(_("Playlist is empty"))
			return
		src = getFocusedRowIndex(rows, getRowIndexForItem(tree, api.getFocusObject(), rows))
		if src < 0:
			ui.message(_("No track focused"))
			return
		last = len(rows) - 1
		down = where in ("down", "last")
		if src == (last if down else 0):
			self.reportPlaylistEdge(down)
			return
		dst = {"up": src - 1, "down": src + 1, "first": 0, "last": last}[where]
		target = getRowTitleAndDuration(rows[dst])[0]
		with HeldModifiers():
			moved, newRow, failed = moveMultipleRows(tree, [src], dst, placeAfter=down)
			if moved and not failed:
				# VLC moves the focus to another track when it moves the focused one
				focusRow(tree, dst)
		if failed or not moved:
			# The tracks may be in other rows now, so the selection can't be trusted
			self.resetPlaylistSelection()
			self.reportTrackMove(_("Move not completed, {count} not moved. Check the playlist order").format(count=1))
			return
		# Selected and cut tracks are stored by position
		order = list(range(len(rows)))
		order.insert(dst, order.pop(src))
		newPositions = {old: new for new, old in enumerate(order)}
		self._plSelectedRows = {newPositions[r] for r in self._plSelectedRows if r in newPositions}
		self._plCutRows = [newPositions.get(r, r) for r in self._plCutRows]
		self._plSelectionAnchor = newPositions.get(self._plSelectionAnchor)
		self._trackMovedUntil = time() + 0.3
		if where == "first":
			# TRANSLATORS: Announced after moving the focused track to the beginning of the playlist
			self.reportTrackMove(_("Moved to the beginning"))
		elif where == "last":
			# TRANSLATORS: Announced after moving the focused track to the end of the playlist
			self.reportTrackMove(_("Moved to the end"))
		elif down:
			# TRANSLATORS: Announced after moving the focused track one place down
			self.reportTrackMove(_("Moved below {target}").format(target=target))
		else:
			# TRANSLATORS: Announced after moving the focused track one place up
			self.reportTrackMove(_("Moved above {target}").format(target=target))

	@script(**speechOnDemand)
	def script_appVolumeControl(self, gesture):
		focused = api.getFocusObject()
		if focused and focused.role == controlTypes.Role.EDITABLETEXT:
			gesture.send()
			return
		if getTrackContainerForItem(focused) is not None:
			mainKey = getattr(gesture, "mainKeyName", "").lower()
			down = mainKey == "downarrow"
			self.movePlaylistFocus(focused, down, lambda: sendPlainArrowKey(down=down))
			return
		gesture.send()
		fg = api.getForegroundObject()
		if hasattr(fg, "reportVolume"):
			self._isMuted = False
			if config.conf['VLC']['reportTimeWhenTrackSlips']:
				sleep(0.05)
				fg.reportVolume()

	__gestures = {
		"kb:NVDA+F5": "controlPaneToForeground",
		"kb:escape": "leaveMenu",
		"kb:f": "toggleFullscreen",
		"kb:F11": "toggleFullscreen",
		"kb:s": "stopPlayback",
		"kb:shift+r": "toggleRecord",
		"kb:control+l": "togglePlaylist",
		"kb:control+upArrow": "appVolumeControl",
		"kb:control+downArrow": "appVolumeControl",
		"kb:control+space": "playlistToggleSelect",
		"kb:shift+downArrow": "playlistSelectDown",
		"kb:shift+upArrow": "playlistSelectUp",
		"kb:control+a": "playlistSelectAll",
		"kb:control+x": "playlistCut",
		"kb:control+shift+x": "playlistCut",
		"kb:control+v": "playlistPasteBefore",
		"kb:control+shift+v": "playlistPasteBeforeExplicit",
		"kb:control+alt+v": "playlistPasteAfter",
	}


class VLC_Dialog(Dialog):

	def event_gainFocus(self):
		self.reportFocus()
		api.setForegroundObject(self)


class VLC_EmbeddedWindow(IAccessible):

	def event_focusEntered(self):
		if self.isPresentableFocusAncestor:
			self.reportFocus()


class VLC_application(qt.Application):
	pass


class VLC_mainWindow(IAccessible):

	# TRANSLATORS: category for VLC input gestures
	scriptCategory = _("VLC Pro")

	speechOnDemand = {"speakOnDemand": True} if hasattr(SpeechMode, "onDemand") else {}

	def _get_playbackControls(self):
		controls = []
		try:
			toolPane = self.getChild(2).getChild(3)
			raw = (
				list(toolPane.children)
				+ list(toolPane.firstChild.children)
				+ list(toolPane.getChild(1).children)
				+ list(toolPane.getChild(2).recursiveDescendants)
			)
			controls = [
				c for c in raw
				if c.role not in (
					controlTypes.Role.GRIP,
					controlTypes.Role.BORDER,
					controlTypes.Role.LAYEREDPANE,
				)
			]
			# Add mute button
			try:
				muteBtn = toolPane.getChild(3).firstChild
				if muteBtn and controlTypes.State.INVISIBLE not in muteBtn.states:
					controls.append(muteBtn)
			except Exception:
				pass
		except Exception:
			pass
		# Include optional bookmark buttons if present
		fg = api.getForegroundObject()
		try:
			bt = fg.simpleNext.simpleNext
		except Exception:
			bt = None
		if bt and bt.processID == self.processID:
			controls.append(bt)
			try:
				if bt.next and bt.next.next:
					controls.append(bt.next.next)
			except Exception:
				pass
		return controls

	def _get_volumeDisplay(self):
		try:
			return self.getChild(2).getChild(3).getChild(3).getChild(1)
		except Exception:
			return None

	def _get_playPauseButton(self):
		try:
			return self.getChild(2).getChild(3).getChild(5)
		except Exception:
			pass
		for ctrl in self.playbackControls:
			info = ("%s %s" % (ctrl.name or "", ctrl.description or "")).lower()
			if "pause" in info or _("Pause").lower() in info or ("play" in info and "playlist" not in info and "stop" not in info):
				return ctrl
		return None

	def getMuteButton(self):
		try:
			muteBtn = self.getChild(2).getChild(3).getChild(3).firstChild
			if muteBtn:
				return muteBtn
		except Exception:
			pass
		for ctrl in self.playbackControls:
			info = ("%s %s" % (ctrl.name or "", ctrl.description or "")).lower()
			if "mute" in info:
				return ctrl
		return None

	def isMuteUnmuteDesc(self, muteBtn):
		if not muteBtn:
			return False
		info = ("%s %s" % (muteBtn.name or "", muteBtn.description or "")).lower()
		return "unmute" in info

	def _findShallowDescendant(self, root, targetRoles, maxDepth=8):
		"""Fast bounded search (never descends into TREEVIEW/LIST items) to avoid heavy MSAA walks."""
		queue = [(root, 0)]
		while queue:
			node, depth = queue.pop(0)
			if depth >= maxDepth:
				continue
			try:
				children = node.children
			except Exception:
				continue
			for child in children:
				try:
					# Lists inside a hidden panel don't report that they are invisible, only the panel does
					if controlTypes.State.INVISIBLE in child.states:
						continue
					role = child.role
					if role in targetRoles:
						return child
					# Never recurse into trees/lists (which can hold hundreds of playlist tracks)
					if role not in (controlTypes.Role.TREEVIEW, controlTypes.Role.LIST):
						queue.append((child, depth + 1))
				except Exception:
					continue
		return None

	def getPlaylistPanel(self):
		"""Returns the visible anchored playlist container inside the main window, or None."""
		try:
			central = self.getChild(2)
			targetRoles = (
				controlTypes.Role.TREEVIEW,
				controlTypes.Role.LIST,
				controlTypes.Role.EDITABLETEXT,
			)
			# Child 1 (or child 0 in some layouts) is the video/playlist stacked pane in VLC 3.x MSAA tree
			for idx in (1, 0):
				try:
					pane = central.getChild(idx)
				except Exception:
					pane = None
				if not pane:
					continue
				if self._findShallowDescendant(pane, targetRoles, maxDepth=8) is not None:
					return pane
		except Exception:
			pass
		return None

	def isAnchoredPlaylistOpen(self, forceCheck=False):
		if not forceCheck:
			return bool(self.appModule.anchoredPlaylist)
		isOpen = self.getPlaylistPanel() is not None
		self.appModule.anchoredPlaylist = isOpen
		return isOpen

	def _findPlaylistTracksTree(self, root, maxDepth=8):
		"""Finds VLC's playlist tracks TREEVIEW/LIST (skipping the left Sources sidebar tree)."""
		queue = [(root, 0)]
		while queue:
			node, depth = queue.pop(0)
			if depth >= maxDepth:
				continue
			try:
				children = node.children
			except Exception:
				continue
			for child in children:
				try:
					if controlTypes.State.INVISIBLE in child.states:
						continue
					role = child.role
					if (
						role in (controlTypes.Role.TREEVIEW, controlTypes.Role.LIST)
						and isPlaylistTrackContainer(child)
					):
						return child
					if role not in (controlTypes.Role.TREEVIEW, controlTypes.Role.LIST):
						queue.append((child, depth + 1))
				except Exception:
					continue
		return None

	def _get_anchoredPlaylist(self):
		panel = self.getPlaylistPanel()
		if panel:
			# Strongly prefer the actual Tracks tree/list (with real file titles) over the Sources sidebar
			tracksTree = self._findPlaylistTracksTree(panel, maxDepth=8)
			if tracksTree is not None:
				return tracksTree
			# Fallback to generic tree/list, search edit box, or split button
			preferredRoles = (
				controlTypes.Role.TREEVIEW,
				controlTypes.Role.LIST,
				controlTypes.Role.EDITABLETEXT,
				controlTypes.Role.SPLITBUTTON,
			)
			for targetRole in preferredRoles:
				found = self._findShallowDescendant(panel, (targetRole,), maxDepth=8)
				if found is not None:
					return found
		try:
			searchBox = self.getChild(2).getChild(1).getChild(2).getChild(2)
			if searchBox.role == controlTypes.Role.EDITABLETEXT and controlTypes.State.INVISIBLE not in searchBox.states:
				return searchBox
		except Exception:
			pass
		try:
			splitButton = self.getChild(2).getChild(1).getChild(1).getChild(3)
			if splitButton.role == controlTypes.Role.SPLITBUTTON and controlTypes.State.INVISIBLE not in splitButton.states:
				return splitButton
		except Exception:
			pass
		return None

	def event_foreground(self):
		api.setFocusObject(self)

	def event_gainFocus(self):
		api.setForegroundObject(self)
		self.description = ""
		try:
			self.isAnchoredPlaylistOpen(forceCheck=True)
		except Exception:
			pass
		if not self.focusDialog():
			# Announce the VLC window title when focusing back into VLC
			# instead of speaking the currently selected playback control (e.g. Mute graphic)
			if self.name:
				ui.message(self.name)
			else:
				self.reportFocus()

	def composeTime(self, t="00:00"):
		"""Convert time from hh:mm:ss or mm:ss to h hours m minutes s seconds."""
		t = (t or "").strip()
		if t.startswith("-"):
			t = t[1:].strip()
		parts = t.split(":")
		if len(parts) == 3:
			hours, minutes, seconds = parts
			try:
				hours = int(hours)
			except ValueError:
				return ""
			if hours > 1:
				# TRANSLATORS: Expressing time, several hours, in plural.
				cTime = _("%d hours ") % hours
			else:
				# TRANSLATORS: Expressing time, one hour, in singular.
				cTime = _("%d hour ") % hours
		elif len(parts) == 2:
			minutes, seconds = parts
			cTime = ""
		else:
			return ""
		try:
			minutes = int(minutes)
			seconds = int(seconds)
		except ValueError:
			return ""
		if minutes > 0:
			if minutes > 1:
				# TRANSLATORS: Expressing time, several minutes, in plural.
				cTime = _("%s%d minutes ") % (cTime, minutes)
			else:
				# TRANSLATORS: Expressing time, one minute, in singular.
				cTime = _("%s%d minute ") % (cTime, minutes)
		if seconds > 1:
			# TRANSLATORS: Expressing time, several seconds, in plural.
			cTime = _("%s %d seconds") % (cTime, seconds)
		else:
			# TRANSLATORS: Expressing time, one second, in singular.
			cTime = _("%s %d second") % (cTime, seconds)
		return cTime.strip()

	def getTrackTitle(self):
		# Primary: StatusBar title child
		try:
			status = self.getChild(1)
			if status and status.role == controlTypes.Role.STATUSBAR:
				title = status.getChild(1).name
				if title and title.strip():
					return title.strip()
		except Exception:
			pass
		# Fallback: Main window title when Status Bar is hidden
		winTitle = (self.name or "").strip()
		suffix = " - vlc media player"
		if winTitle.lower().endswith(suffix):
			return winTitle[:-len(suffix)].strip()
		if winTitle and winTitle.lower() != "vlc media player":
			return winTitle
		return ""

	def getRawTime(self):
		# Primary: StatusBar time child (e.g. "01:23/04:56")
		try:
			status = self.getChild(1)
			if status and status.role == controlTypes.Role.STATUSBAR:
				for child in reversed(status.children):
					if child.name and "/" in child.name:
						return child.name.strip()
		except Exception:
			pass
		# Fallback: always-visible Seek Bar [0]=Elapsed, [2]=Total/Remaining
		try:
			seekBar = self.getChild(2).getChild(2)
			if seekBar and seekBar.childCount >= 3:
				elapsed = (seekBar.getChild(0).name or "").strip()
				total = (seekBar.getChild(2).name or "").strip()
				if total.startswith("-"):
					total = total[1:].strip()
				if elapsed or total:
					return "%s/%s" % (elapsed, total)
		except Exception:
			pass
		return ""

	def getStatusBarSpeed(self):
		try:
			status = self.getChild(1)
			if status and status.role == controlTypes.Role.STATUSBAR:
				for child in status.children:
					if child.name and isSpeedString(child.name):
						return child.name.strip()
		except Exception:
			pass
		return ""

	def isPlaying(self):
		"""Looks at the Play/Pause button to see if playback is active."""
		btn = self.playPauseButton
		if not btn:
			return False
		info = ("%s %s" % (btn.name or "", btn.description or "")).lower()
		# TRANSLATORS: As seen in the button Play/Pause of the interface
		return _("Pause").lower() in info or "pause" in info

	def getControlCheckbox(self, c):
		"""Returns the toolbar checkbox object: c=1=Shuffle and c=2=Repeat."""
		try:
			children = self.getChild(2).getChild(3).children
			keywords = ("random", "shuffle") if c == 1 else ("loop", "repeat")
			for ch in children:
				if ch.role == controlTypes.Role.CHECKBOX:
					info = ("%s %s" % (ch.name or "", ch.description or "")).lower()
					if any(k in info for k in keywords):
						return ch
			return children[3:][-c]
		except Exception:
			return None

	def isChecked(self, c):
		"""Looks if checked: c=1=Shuffle and c=2=Repeat."""
		btn = self.getControlCheckbox(c)
		if btn:
			try:
				return controlTypes.State.CHECKED in btn.states
			except Exception:
				pass
		return False

	def _pollCheckboxChecked(self, btn, before, timeout=0.05):
		"""Polls a checkbox's CHECKED state in 10ms ticks until it changes or timeout expires."""
		if not btn:
			sleep(0.02)
			return before
		deadline = time() + timeout
		while time() < deadline:
			sleep(0.01)
			try:
				now = controlTypes.State.CHECKED in btn.states
			except Exception:
				return before
			if now != before:
				return now
		try:
			return controlTypes.State.CHECKED in btn.states
		except Exception:
			return before

	def _pollMuteDesc(self, muteBtn, wasUnmute, timeout=0.06):
		"""Polls the Mute button description in 10ms ticks until it flips or timeout expires."""
		if not muteBtn:
			sleep(0.02)
			return
		deadline = time() + timeout
		while time() < deadline:
			sleep(0.01)
			if self.isMuteUnmuteDesc(muteBtn) != wasUnmute:
				return

	def getLoopModeLabel(self, mode):
		if mode == LOOP_ALL:
			# TRANSLATORS: Loop all playlist items mode
			return _("Loop all")
		elif mode == LOOP_ONE:
			# TRANSLATORS: Loop current single item mode
			return _("Loop one")
		# TRANSLATORS: No loop mode
		return _("No loop")

	def advanceAndSpeakLoop(self, btn, triggerFn):
		"""Triggers loop toggle and accurately announces Loop all -> Loop one -> No loop with 0ms delay."""
		now = time()
		rapid = (now - self.appModule._lastLoopTime) < 0.30
		beforeChecked = None
		if btn and not rapid:
			try:
				beforeChecked = (controlTypes.State.CHECKED in btn.states)
			except Exception:
				beforeChecked = None

		triggerFn()
		self.appModule._lastLoopTime = time()

		if rapid or beforeChecked is None:
			# Advance deterministically: No loop -> Loop all -> Loop one -> No loop
			self.appModule._loopMode = (self.appModule._loopMode + 1) % 3
			ui.message(self.getLoopModeLabel(self.appModule._loopMode))
			return

		if not beforeChecked:
			# Was definitely No loop -> always becomes Loop all
			self.appModule._loopMode = LOOP_ALL
			ui.message(self.getLoopModeLabel(LOOP_ALL))
			return

		# beforeChecked is True: either Loop all or Loop one
		if self.appModule._loopMode == LOOP_ALL:
			self.appModule._loopMode = LOOP_ONE
			ui.message(self.getLoopModeLabel(LOOP_ONE))
		elif self.appModule._loopMode == LOOP_ONE:
			self.appModule._loopMode = LOOP_NONE
			ui.message(self.getLoopModeLabel(LOOP_NONE))
		else:
			# Loop was already enabled before NVDA tracked it: poll up to 180ms to see if it turns off
			afterChecked = self._pollCheckboxChecked(btn, True, timeout=0.18)
			if not afterChecked:
				self.appModule._loopMode = LOOP_NONE
			else:
				self.appModule._loopMode = LOOP_ONE
			ui.message(self.getLoopModeLabel(self.appModule._loopMode))

	def advanceAndSpeakMute(self, muteBtn, triggerFn):
		"""Triggers mute toggle and announces Muted/Unmuted immediately without MSAA lag."""
		now = time()
		rapid = (now - self.appModule._lastMuteTime) < 0.30
		if muteBtn and not rapid:
			wasMuted = self.isMuteUnmuteDesc(muteBtn)
			nextMuted = not wasMuted
		else:
			nextMuted = not self.appModule._isMuted
		triggerFn()
		self.appModule._lastMuteTime = time()
		self.appModule._isMuted = nextMuted
		if nextMuted:
			# TRANSLATORS: Message when VLC audio is muted
			ui.message(_("Muted"))
		else:
			# TRANSLATORS: Message when VLC audio is unmuted
			ui.message(_("Unmuted"))

	def sayElapsedTime(self):
		rawTime = self.getRawTime()
		if rawTime and "/" in rawTime:
			elapsedTime = rawTime.split("/")[0]
			spoken = self.composeTime(elapsedTime)
			if spoken:
				ui.message(spoken)

	def _parseTimeToSeconds(self, t):
		t = (t or "").strip()
		if t.startswith("-"):
			t = t[1:].strip()
		parts = t.split(":")
		try:
			if len(parts) == 3:
				return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
			elif len(parts) == 2:
				return int(parts[0]) * 60 + int(parts[1])
		except ValueError:
			pass
		return None

	def _formatSecondsToTimeStr(self, totalSeconds):
		hours, rem = divmod(max(0, int(totalSeconds)), 3600)
		minutes, seconds = divmod(rem, 60)
		if hours > 0:
			return "%d:%02d:%02d" % (hours, minutes, seconds)
		return "%d:%02d" % (minutes, seconds)

	def _isTimeLayerActive(self):
		return time() <= self.appModule._timeLayerUntil

	def _clearTimeLayer(self):
		self.appModule._timeLayerUntil = 0.0

	def sayTimePart(self, kind):
		if not self.getTrackTitle():
			# TRANSLATORS: Message when the playlist is empty and there is no track to play
			ui.message(_("Empty"))
			return
		rawTime = self.getRawTime()
		if not rawTime or "/" not in rawTime:
			# TRANSLATORS: Message when playback time cannot be read
			ui.message(_("Time not available"))
			return
		elapsedRaw, totalRaw = rawTime.split("/", 1)
		if kind == "elapsed":
			spoken = self.composeTime(elapsedRaw)
		elif kind == "total":
			spoken = self.composeTime(totalRaw)
		elif kind == "remaining":
			elapsedSec = self._parseTimeToSeconds(elapsedRaw)
			totalSec = self._parseTimeToSeconds(totalRaw)
			if elapsedSec is not None and totalSec is not None:
				spoken = self.composeTime(self._formatSecondsToTimeStr(max(0, totalSec - elapsedSec)))
			else:
				spoken = ""
		else:
			spoken = ""
		if spoken:
			ui.message(spoken)
		else:
			# TRANSLATORS: Message when playback time cannot be read
			ui.message(_("Time not available"))

	def reportVolume(self):
		vol = self.volumeDisplay
		if vol and vol.value:
			valStr = str(vol.value).strip()
			if valStr and "%" not in valStr:
				valStr = "%s%%" % valStr
			# TRANSLATORS: Volume level announcement
			ui.message(_("Volume %s") % valStr)

	def moveToItem(self, index):
		toolPaneItems = [
			item for item in self.playbackControls
			if controlTypes.State.INVISIBLE not in item.states
			and controlTypes.State.UNAVAILABLE not in item.states
		]
		if len(toolPaneItems) == 0:
			if self.appModule.isVlcFullscreen(self.windowHandle):
				# TRANSLATORS: Message when pressing Tab while VLC is in full screen and playback controls are hidden.
				ui.message(_("No controls, exit full screen first"))
			else:
				# TRANSLATORS: Message when there are no playback controls visible on screen, or the addon can't find them.
				ui.message(_("There are no controls available"))
			return
		if index >= len(toolPaneItems):
			index = 0
		if index < 0:
			index = len(toolPaneItems) - 1
		speakObject(toolPaneItems[index])
		api.setNavigatorObject(toolPaneItems[index])
		api.setMouseObject(toolPaneItems[index])
		self.appModule.tpItemIndex = index

	def script_moveToNextItem(self, gesture):
		if self.isAnchoredPlaylistOpen():
			gesture.send()
			return
		try:
			self.moveToItem(self.appModule.tpItemIndex + 1)
		except Exception:
			gesture.send()

	def script_moveToPreviousItem(self, gesture):
		if self.isAnchoredPlaylistOpen():
			gesture.send()
			return
		try:
			self.moveToItem(self.appModule.tpItemIndex - 1)
		except Exception:
			gesture.send()

	@script(**speechOnDemand)
	def script_backAndForward(self, gesture):
		gesture.send()
		if not self.isAnchoredPlaylistOpen() and config.conf['VLC']['reportTimeWhenTrackSlips']:
			sleep(0.05)
			self.sayElapsedTime()

	@script(**speechOnDemand)
	def script_readStatusBar(self, gesture):
		if self.isAnchoredPlaylistOpen():
			gesture.send()
			return
		messages = []
		try:
			title = self.getTrackTitle()
			if not title:
				# TRANSLATORS: Message when the playlist is empty and there is no track to play
				ui.message(_("Empty"))
				return
			messages.append(title)
			rawTime = self.getRawTime()
			if rawTime and "/" in rawTime:
				elapsedRaw, totalRaw = rawTime.split("/", 1)
				elapsedTime = self.composeTime(elapsedRaw)
				totalTime = self.composeTime(totalRaw)
				if elapsedTime or totalTime:
					# TRANSLATORS: elapsed time of total time
					messages.append(_("%s of %s") % (elapsedTime, totalTime))
			if self.isPlaying():
				# TRANSLATORS: When announces that a track is playing
				messages.append(_("playing"))

			checkedItems = []
			for o in self.playbackControls:
				if o.role == controlTypes.Role.CHECKBOX and controlTypes.State.CHECKED in o.states:
					desc = stripHtmlTags(o.description or o.name or "")
					cleanDesc = desc.replace("&", "").split("\t")[0].strip()
					if cleanDesc.lower() in ("record", _("Record").lower()):
						self.appModule._isRecording = True
						continue
					if ("loop" in desc.lower() or "repeat" in desc.lower()) and self.appModule._loopMode in (LOOP_ALL, LOOP_ONE):
						checkedItems.append(self.getLoopModeLabel(self.appModule._loopMode))
					elif desc:
						checkedItems.append("%s %s" % (desc, controlTypes.stateLabels[controlTypes.State.CHECKED]))

			if self.appModule._isRecording:
				# TRANSLATORS: Status bar indicator when recording is active
				messages.append(_("recording"))

			muteBtn = self.getMuteButton()
			if self.appModule._isMuted or self.isMuteUnmuteDesc(muteBtn):
				self.appModule._isMuted = True
				messages.append(_("Muted"))

			if checkedItems:
				messages.append(", ".join(checkedItems))

			ui.message("; ".join(messages))
		except Exception:
			pass
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_readStatusBar.__doc__ = _("Reads the information of the current playback.")

	def script_doAction(self, gesture):
		if self.isAnchoredPlaylistOpen():
			gesture.send()
			return
		obj = api.getNavigatorObject()
		if obj not in self.playbackControls:
			gesture.send()
			return

		info = ("%s %s" % (obj.name or "", obj.description or "")).lower()
		isLoopCtrl = ("loop" in info or "repeat" in info)
		isMuteCtrl = ("mute" in info)
		isFullscreenCtrl = ("fullscreen" in info or "full screen" in info)
		isStopCtrl = ("stop" in info and "loop" not in info)
		fsHwnd = winUser.getForegroundWindow() if isFullscreenCtrl else None
		fsBefore = self.appModule.isVlcFullscreen(fsHwnd) if isFullscreenCtrl else False
		stopWasActive = False
		if isStopCtrl:
			stopWasActive = self.isPlaying() or any(ch.isdigit() for ch in self.getRawTime())

		try:
			if isLoopCtrl:
				self.advanceAndSpeakLoop(obj, obj.doAction)
			elif isMuteCtrl:
				self.advanceAndSpeakMute(obj, obj.doAction)
			elif isStopCtrl:
				obj.doAction()
				self.appModule._isFullscreen = False
				self.appModule._isRecording = False
				ui.message(_("Stopped") if stopWasActive else _("Already stopped"))
			elif isFullscreenCtrl:
				obj.doAction()
				fsAfter = self.appModule._waitForFullscreenChange(fsBefore, fsHwnd)
				self.appModule._isFullscreen = fsAfter
				if not fsBefore and fsAfter:
					ui.message(_("Full Screen is shown"))
				elif fsBefore and not fsAfter:
					ui.message(_("Exited full screen"))
				elif not fsBefore and not fsAfter:
					ui.message(_("Full screen not available"))
			else:
				obj.doAction()
				sleep(0.04)
				for state in obj.states:
					if state in controlTypes.stateLabels:
						ui.message(controlTypes.stateLabels[state])
				if obj.role == controlTypes.Role.CHECKBOX and controlTypes.State.CHECKED not in obj.states:
					ui.message(_("unchecked"))
		except Exception:
			api.moveMouseToNVDAObject(obj)
			x, y = winUser.getCursorPos()
			if api.getDesktopObject().objectFromPoint(x, y) == obj:
				if isLoopCtrl:
					self.advanceAndSpeakLoop(obj, self.mouseClick)
				elif isMuteCtrl:
					self.advanceAndSpeakMute(obj, self.mouseClick)
				elif isStopCtrl:
					self.mouseClick()
					self.appModule._isFullscreen = False
					self.appModule._isRecording = False
					ui.message(_("Stopped") if stopWasActive else _("Already stopped"))
				elif isFullscreenCtrl:
					self.mouseClick()
					fsAfter = self.appModule._waitForFullscreenChange(fsBefore, fsHwnd)
					self.appModule._isFullscreen = fsAfter
					if not fsBefore and fsAfter:
						ui.message(_("Full Screen is shown"))
					elif fsBefore and not fsAfter:
						ui.message(_("Exited full screen"))
					elif not fsBefore and not fsAfter:
						ui.message(_("Full screen not available"))
				else:
					self.mouseClick()
			else:
				tones.beep(200, 50)
		self.focusDialog()

	def mouseClick(self, button="left"):
		if controlTypes.State.INVISIBLE in api.getMouseObject().states:
			return False
		if button == "left":
			winUser.mouse_event(winUser.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
			winUser.mouse_event(winUser.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
			return True
		if button == "right":
			winUser.mouse_event(winUser.MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
			winUser.mouse_event(winUser.MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
			return True
		return False

	def getDialog(self):
		fg = api.getForegroundObject()
		if hasattr(fg, "playbackControls"):
			obj = fg.simpleNext
			while obj:
				if obj.processID == fg.processID and controlTypes.State.INVISIBLE not in obj.states:
					return obj
				obj = obj.simpleNext
		return None

	def focusDialog(self):
		dlg = self.getDialog()
		if not dlg:
			return False
		if not dlg.setFocus():
			api.moveMouseToNVDAObject(dlg)
			self.mouseClick()
		return True

	def script_repeat(self, gesture):
		if self.isAnchoredPlaylistOpen():
			gesture.send()
			return
		btn = self.getControlCheckbox(2)
		self.advanceAndSpeakLoop(btn, gesture.send)
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_repeat.__doc__ = _("Cycles loop mode and announces Loop all, Loop one, or No loop.")

	@script(**speechOnDemand)
	def script_timeLayer(self, gesture):
		if self.isAnchoredPlaylistOpen():
			gesture.send()
			return
		if self._isTimeLayerActive():
			self._clearTimeLayer()
			self.sayTimePart("total")
			return
		self.appModule._timeLayerUntil = time() + 3.0
		tones.beep(200, 40)
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_timeLayer.__doc__ = _("Enters time mode (low beep), then press E for elapsed time, R for remaining time, or T for total time.")

	@script(**speechOnDemand)
	def script_elapsedTime(self, gesture):
		if self.isAnchoredPlaylistOpen():
			gesture.send()
			return
		if self._isTimeLayerActive():
			self._clearTimeLayer()
			self.sayTimePart("elapsed")
			return
		gesture.send()
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_elapsedTime.__doc__ = _("Announces elapsed time when pressed after T; otherwise passes E to VLC.")

	@script(**speechOnDemand)
	def script_shuffle(self, gesture):
		if self.isAnchoredPlaylistOpen():
			gesture.send()
			return
		if self._isTimeLayerActive():
			self._clearTimeLayer()
			self.sayTimePart("remaining")
			return
		now = time()
		rapid = (now - self.appModule._lastShuffleTime) < 0.30
		btn = self.getControlCheckbox(1)
		if btn and not rapid:
			try:
				before = (controlTypes.State.CHECKED in btn.states)
			except Exception:
				before = self.appModule._lastShuffleState
			nextState = not before
		else:
			nextState = not self.appModule._lastShuffleState
		gesture.send()
		self.appModule._lastShuffleTime = time()
		self.appModule._lastShuffleState = nextState
		stateText = controlTypes.stateLabels[controlTypes.State.CHECKED] if nextState else _("unchecked")
		ui.message("%s %s" % (_("Shuffle mode"), stateText))

	def script_toggleMute(self, gesture):
		if self.isAnchoredPlaylistOpen():
			gesture.send()
			return
		muteBtn = self.getMuteButton()
		self.advanceAndSpeakMute(muteBtn, gesture.send)
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_toggleMute.__doc__ = _("Toggles mute and announces Muted or Unmuted.")

	def script_normalSpeed(self, gesture):
		gesture.send()
		if self.isAnchoredPlaylistOpen():
			return
		sleep(0.01)
		speed = self.getStatusBarSpeed() or "1.00x"
		self.appModule._lastSpeed = speed.lower()
		ui.message(_("Normal speed: %s") % speed)
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_normalSpeed.__doc__ = _("Resets playback speed to normal and announces Normal speed with its value.")

	def script_speedKey(self, gesture):
		gesture.send()
		if self.isAnchoredPlaylistOpen():
			return
		sleep(0.1)
		speed = self.getStatusBarSpeed()
		if speed:
			speedClean = speed.lower()
			if speedClean != self.appModule._lastSpeed:
				self.appModule._lastSpeed = speedClean
				ui.message(formatSpeedMessage(speed))

	@script(**speechOnDemand)
	def script_sayVolume(self, gesture):
		gesture.send()
		if self.isAnchoredPlaylistOpen():
			return
		self.appModule._isMuted = False
		if config.conf['VLC']['reportTimeWhenTrackSlips']:
			sleep(0.05)
			self.reportVolume()

	def script_pushToFront(self, gesture):
		if not self.focusDialog():
			target = self.anchoredPlaylist
			if target:
				if not target.setFocus():
					api.setNavigatorObject(target)
					api.moveMouseToNVDAObject(target)
					self.mouseClick()
	# TRANSLATORS: message shown in Input gestures dialog for this script
	script_pushToFront.__doc__ = _("Brings panels or dialogs that are displayed on the screen, but NVDA is unable to focus automatically to the fore.")

	__gestures = {
		"kb:I": "readStatusBar",
		"kb:T": "timeLayer",
		"kb:E": "elapsedTime",
		"kb:L": "repeat",
		"kb:R": "shuffle",
		"kb:M": "toggleMute",
		"kb:[": "speedKey",
		"kb:]": "speedKey",
		"kb:=": "normalSpeed",
		"kb:+": "speedKey",
		"kb:-": "speedKey",
		"kb:Tab": "moveToNextItem",
		"kb:Shift+Tab": "moveToPreviousItem",
		"kb:Control+RightArrow": "backAndForward",
		"kb:Control+LeftArrow": "backAndForward",
		"kb:Shift+RightArrow": "backAndForward",
		"kb:Shift+LeftArrow": "backAndForward",
		"kb:Alt+RightArrow": "backAndForward",
		"kb:Alt+LeftArrow": "backAndForward",
		"kb:Alt+Control+RightArrow": "backAndForward",
		"kb:Alt+Control+LeftArrow": "backAndForward",
		"kb:RightArrow": "backAndForward",
		"kb:LeftArrow": "backAndForward",
		"kb:upArrow": "sayVolume",
		"kb:downArrow": "sayVolume",
		"kb:enter": "doAction",
		"kb:control+tab": "pushToFront",
	}


class VLC_pane(qt.LayeredPane):

	def event_gainFocus(self):
		if self.simpleParent and self.simpleParent.role == controlTypes.Role.PANEL:
			# Return focus to main window when leaving anchored playlist pane
			fg = api.getForegroundObject()
			if hasattr(fg, "playbackControls"):
				api.setFocusObject(fg)
				if self.appModule.anchoredPlaylist:
					self.appModule.anchoredPlaylist = False
					if fg.name:
						ui.message(fg.name)
		elif self.name:
			ui.message(self.name)
			rGen = self.recursiveDescendants
			timeout = time() + 0.10
			while True:
				if time() > timeout:
					break
				try:
					if py3flag:
						obj = rGen.__next__()
					else:
						obj = rGen.next()
				except StopIteration:
					break
				if (
					obj.name
					and obj.role == controlTypes.Role.STATICTEXT
					and controlTypes.State.INVISIBLE not in obj.states
					and obj.next
					and obj.next.role not in (
						controlTypes.Role.EDITABLETEXT,
						controlTypes.Role.COMBOBOX,
						controlTypes.Role.SPINBUTTON,
					)
				):
					ui.message(obj.name)

	def event_focusEntered(self):
		if self.simpleParent and self.simpleParent.role == controlTypes.Role.PANEL:
			# Announces the anchored playlist
			if not self.appModule.isPlaylistOpening():
				speakObject(self.simpleParent)
			self.appModule.anchoredPlaylist = True


class VLC_spinButton(IAccessible):

	def event_gainFocus(self):
		if self.value:
			ui.message(self.value)
		else:
			self.reportFocus()

	def event_valueChange(self):
		if self.value:
			ui.message(self.value)


class VLC_goToTimeField(IAccessible):
	"""The hours, minutes and seconds field of the Go to Time dialog (Ctrl+T).
	VLC exposes no name or value for it, so both come from the TimeEntry kept by the appModule."""

	# TRANSLATORS: category for VLC input gestures
	scriptCategory = _("VLC Pro")

	_cache_name = False
	_cache_value = False

	def _get_entry(self):
		entry = self.appModule._goToTime
		return entry if entry and entry.hwnd == self.windowHandle else None

	_cache_entry = False

	def _get_name(self):
		entry = self.entry
		if not entry:
			return None
		return {
			# TRANSLATORS: Hours part of the time field in the Go to Time dialog
			HOURS: _("Hours"),
			# TRANSLATORS: Minutes part of the time field in the Go to Time dialog
			MINUTES: _("Minutes"),
			# TRANSLATORS: Seconds part of the time field in the Go to Time dialog
			SECONDS: _("Seconds"),
		}[entry.part]

	def _get_value(self):
		entry = self.entry
		return str(entry.value) if entry else None

	def _getMainWindow(self):
		try:
			owner = winUser.getWindow(self.windowHandle, winUser.GW_OWNER)
			obj = getNVDAObjectFromEvent(owner, winUser.OBJID_CLIENT, 0) if owner else None
		except Exception:
			return None
		return obj if isinstance(obj, VLC_mainWindow) else None

	def _getPlaybackSeconds(self):
		"""Playback time in seconds, which is what VLC puts in the field when the dialog opens."""
		mainWindow = self._getMainWindow()
		rawTime = mainWindow.getRawTime() if mainWindow else ""
		if "/" not in rawTime:
			return 0
		elapsedRaw, totalRaw = rawTime.split("/", 1)
		seconds = mainWindow._parseTimeToSeconds(elapsedRaw) or 0
		if elapsedRaw.strip().startswith("-"):
			# VLC is showing the remaining time instead of the elapsed time
			seconds = (mainWindow._parseTimeToSeconds(totalRaw) or 0) - seconds
		return max(0, seconds)

	def _composeEntryTime(self):
		return VLC_mainWindow.composeTime(self, self.entry.timeString)

	def _sendDigit(self, digit):
		# Numpad virtual keys type the same digit in every keyboard layout.
		KeyboardInputGesture(set(), winUser.VK_NUMPAD0 + digit, 0, False).send()

	def _typeIntoVLC(self):
		"""Replaces the whole time in VLC's field with the time of the entry."""
		# Home goes to the hours without selecting them. Moving to the minutes and back selects them,
		# and VLC goes to the next part by itself after every two digits.
		for key in ("home", "control+rightArrow", "control+leftArrow"):
			KeyboardInputGesture.fromName(key).send()
		for digit in self.entry.digits:
			self._sendDigit(int(digit))
		braille.handler.handleUpdate(self)

	def _reportPart(self):
		ui.message("%s %s" % (self.name, self.value))
		braille.handler.handleUpdate(self)

	def event_gainFocus(self):
		isNew = not self.entry
		if isNew:
			self.appModule._goToTime = TimeEntry(self.windowHandle, self._getPlaybackSeconds())
		super(VLC_goToTimeField, self).event_gainFocus()
		if isNew:
			# TRANSLATORS: Time shown when the Go to Time dialog opens
			ui.message(_("Current time: %s") % self._composeEntryTime())

	def event_valueChange(self):
		# Changes are announced by the scripts
		pass

	def event_typedCharacter(self, *args, **kwargs):
		# These are the digits sent by _typeIntoVLC
		pass

	def script_typeDigit(self, gesture):
		if not self.entry:
			gesture.send()
			return
		digit = int(gesture.mainKeyName[-1])
		complete = self.entry.typeDigit(digit)
		if complete is None:
			tones.beep(200, 40)
			# TRANSLATORS: Announced when the typed hours, minutes or seconds are too high
			ui.message(_("Maximum %d") % self.entry.maximum)
			return
		self._typeIntoVLC()
		ui.message(str(digit))
		if complete:
			if self.entry.movePart(1):
				self._reportPart()
			else:
				ui.message(self._composeEntryTime())

	def script_clearPart(self, gesture):
		if not self.entry:
			gesture.send()
			return
		self.entry.clearPart()
		self._typeIntoVLC()
		self._reportPart()

	def script_changeValue(self, gesture):
		if not self.entry:
			gesture.send()
			return
		self.entry.changeValue({"upArrow": 1, "downArrow": -1, "pageUp": 10, "pageDown": -10}[gesture.mainKeyName])
		self._typeIntoVLC()
		ui.message(self.value)

	def script_nextPart(self, gesture):
		if self.entry:
			self.entry.movePart(1)
			self._reportPart()
		else:
			gesture.send()

	def script_previousPart(self, gesture):
		if self.entry:
			self.entry.movePart(-1)
			self._reportPart()
		else:
			gesture.send()

	def script_firstPart(self, gesture):
		if self.entry:
			self.entry.setPart(HOURS)
			self._reportPart()
		else:
			gesture.send()

	def script_lastPart(self, gesture):
		if self.entry:
			self.entry.setPart(SECONDS)
			self._reportPart()
		else:
			gesture.send()

	def script_tab(self, gesture):
		if self.entry and self.entry.movePart(1):
			self._reportPart()
			return
		# Leave the field: VLC itself has to go through hours, minutes and seconds
		KeyboardInputGesture.fromName("home").send()
		for part in (HOURS, MINUTES, SECONDS):
			gesture.send()

	def script_shiftTab(self, gesture):
		if self.entry and self.entry.movePart(-1):
			self._reportPart()
			return
		# Leave the field from the hours, the first part for VLC as well
		KeyboardInputGesture.fromName("home").send()
		gesture.send()

	def script_reportTime(self, gesture):
		if self.entry:
			ui.message(self._composeEntryTime())
		else:
			gesture.send()

	def script_accept(self, gesture):
		# The time is already in VLC's field. This is a script so that Enter waits for pending digits.
		gesture.send()

	__gestures = {
		"kb:upArrow": "changeValue",
		"kb:downArrow": "changeValue",
		"kb:pageUp": "changeValue",
		"kb:pageDown": "changeValue",
		"kb:rightArrow": "nextPart",
		"kb:leftArrow": "previousPart",
		"kb:control+rightArrow": "nextPart",
		"kb:control+leftArrow": "previousPart",
		"kb:home": "firstPart",
		"kb:end": "lastPart",
		"kb:tab": "tab",
		"kb:shift+tab": "shiftTab",
		"kb:backspace": "clearPart",
		"kb:delete": "clearPart",
		"kb:space": "reportTime",
		"kb:enter": "accept",
		"kb:numpadEnter": "accept",
	}
	for _digit in range(10):
		__gestures["kb:%d" % _digit] = "typeDigit"
		__gestures["kb:numLockNumpad%d" % _digit] = "typeDigit"
	del _digit


class VLC_goToTimeResetButton(IAccessible):
	"""The Go to Time dialog's reset button, which only has an icon and a tooltip."""

	description = None

	def _get_name(self):
		return super(VLC_goToTimeResetButton, self)._get_description()

	def _resetEntry(self):
		entry = self.appModule._goToTime
		if entry:
			entry.setSeconds(0)
			entry.setPart(HOURS)
			ui.message(VLC_mainWindow.composeTime(self, entry.timeString))

	def doAction(self, index=None):
		super(VLC_goToTimeResetButton, self).doAction(index)
		self._resetEntry()

	def script_reset(self, gesture):
		gesture.send()
		self._resetEntry()

	__gestures = {
		"kb:space": "reset",
		"kb:enter": "reset",
		"kb:numpadEnter": "reset",
	}


class VLC_mediaInfo(IAccessible):

	def script_nextControl(self, gesture):
		if self.role == controlTypes.Role.EDITABLETEXT and not self.next:
			self.parent.getChild(1).doAction()
		else:
			gesture.send()

	def script_previousControl(self, gesture):
		if self.role == controlTypes.Role.EDITABLETEXT and not self.next:
			self.simplePrevious.simplePrevious.doAction()
		else:
			gesture.send()

	__gestures = {
		"kb:Tab": "nextControl",
		"kb:Shift+Tab": "previousControl",
	}


class VLC_AnchoredPlaylist(IAccessible):
	pass


class VLC_PlaylistMoveKeys(IAccessible):
	"""Keys that move the focused track. They are not in the app module, so that they keep selecting text in edit fields."""

	# TRANSLATORS: category for VLC input gestures
	scriptCategory = _("VLC Pro")

	def script_moveTrackUp(self, gesture):
		self.appModule.moveFocusedTrack("up")
	script_moveTrackUp.__doc__ = _("Moves the focused playlist track up one place.")

	def script_moveTrackDown(self, gesture):
		self.appModule.moveFocusedTrack("down")
	script_moveTrackDown.__doc__ = _("Moves the focused playlist track down one place.")

	def script_moveTrackToBeginning(self, gesture):
		self.appModule.moveFocusedTrack("first")
	script_moveTrackToBeginning.__doc__ = _("Moves the focused playlist track to the beginning of the playlist.")

	def script_moveTrackToEnd(self, gesture):
		self.appModule.moveFocusedTrack("last")
	script_moveTrackToEnd.__doc__ = _("Moves the focused playlist track to the end of the playlist.")

	__gestures = {
		"kb:control+shift+upArrow": "moveTrackUp",
		"kb:control+shift+downArrow": "moveTrackDown",
		"kb:control+shift+home": "moveTrackToBeginning",
		"kb:control+shift+end": "moveTrackToEnd",
	}


class VLC_PlaylistTree(VLC_PlaylistMoveKeys):

	def _get_isPresentableFocusAncestor(self):
		if self.appModule.isPlaylistOpening():
			return False
		return super(VLC_PlaylistTree, self).isPresentableFocusAncestor


class VLC_Splitter(IAccessible):
	"""The divider around the playlist lists, which NVDA would call a split button when focus goes inside it."""
	isPresentableFocusAncestor = False


class VLC_PlaylistTrackItem(VLC_PlaylistMoveKeys):

	def event_gainFocus(self):
		if time() < self.appModule._trackMovedUntil:
			return
		# In VLC's multi-column Detailed List (Title, Duration, Album), Qt5 can focus the Duration cell;
		# read both Title and Duration cleanly regardless of which column currently has focus.
		cells = getRowCellsOnSameRow(self)
		if len(cells) > 1:
			title, duration = getRowTitleAndDuration(self)
			parts = []
			if title:
				parts.append(title)
			if duration and duration != title:
				parts.append(duration)
			if self.appModule._plSelectedRows or self.appModule._plCutRows:
				tree = getTrackContainerForItem(self)
				if tree:
					rows = getPlaylistRows(tree, focusedItem=self)
					idx = getRowIndexForItem(tree, self, rows)
					if idx in self.appModule._plCutRows:
						parts.append(_("cut"))
					elif idx in self.appModule._plSelectedRows:
						parts.append(_("selected"))
			if parts:
				ui.message(", ".join(parts))
				return

		if not self.name and self.appModule.isPlaylistOpening():
			# VLC first focuses an unnamed item of the Sources list, before the focus moves to the tracks
			return
		super(VLC_PlaylistTrackItem, self).event_gainFocus()
		# Zero overhead when nothing is selected or cut
		if not self.appModule._plSelectedRows and not self.appModule._plCutRows:
			return
		tree = getTrackContainerForItem(self)
		if not tree:
			return
		rows = getPlaylistRows(tree, focusedItem=self)
		idx = getRowIndexForItem(tree, self, rows)
		if idx < 0:
			return
		if idx in self.appModule._plCutRows:
			# TRANSLATORS: Spoken state tag for a playlist track marked as cut
			ui.message(_("cut"))
		elif idx in self.appModule._plSelectedRows:
			# TRANSLATORS: Spoken state tag for a playlist track marked as selected
			ui.message(_("selected"))

	def _selectLegacyListItem(self, item):
		if item and item.role == controlTypes.Role.LISTITEM:
			item.scrollIntoView()
			api.setNavigatorObject(item)
			api.moveMouseToNVDAObject(item)
			x, y = winUser.getCursorPos()
			if api.getDesktopObject().objectFromPoint(x, y) == item:
				winUser.mouse_event(winUser.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
				winUser.mouse_event(winUser.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
				item.setFocus()
				api.setFocusObject(item)
				if item.name:
					ui.message(item.name)
			else:
				tones.beep(200, 20)

	def script_nextItem(self, gesture):
		if self.role == controlTypes.Role.LISTITEM and self.windowText == u"StandardPLPanelClassWindow":
			self._selectLegacyListItem(self.simpleNext)
		else:
			self.appModule.movePlaylistFocus(self, True, gesture.send)

	def script_previousItem(self, gesture):
		if self.role == controlTypes.Role.LISTITEM and self.windowText == u"StandardPLPanelClassWindow":
			self._selectLegacyListItem(self.simplePrevious)
		else:
			self.appModule.movePlaylistFocus(self, False, gesture.send)

	__gestures = {
		"kb:downArrow": "nextItem",
		"kb:upArrow": "previousItem",
	}


class VLC_StatusBar(IAccessible):
	pass


class VLC_EditableText(QTEditableText):

	def initOverlayClass(self):
		super(QTEditableText, self).initOverlayClass()
		if self.language not in SpecialAlphanumeric:
			# TRANSLATORS: Special alphanumeric characters in your local alphabet.
			self.alphanumeric = printable[:62] + _("SpecialAlphanumericCharactersInYourLanguage")


class VLCSettings(settingsDialogs.SettingsDialog):
	# TRANSLATORS: Settings dialog title
	title = _("VLC appModule settings")

	def makeSettings(self, sizer):
		# TRANSLATORS: Report time checkbox
		self.reportTimeEnabled = wx.CheckBox(self, wx.NewId(), label=_("Announce elapsed time and volume"))
		self.reportTimeEnabled.SetValue(config.conf['VLC']['reportTimeWhenTrackSlips'])
		sizer.Add(self.reportTimeEnabled, border=10, flag=wx.BOTTOM)

	def postInit(self):
		self.reportTimeEnabled.SetFocus()

	def onOk(self, evt):
		config.conf['VLC']['reportTimeWhenTrackSlips'] = self.reportTimeEnabled.GetValue()
		super(VLCSettings, self).onOk(evt)
