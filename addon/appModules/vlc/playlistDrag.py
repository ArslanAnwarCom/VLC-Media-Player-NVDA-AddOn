# -*- coding: UTF-8 -*-

# Accessible Playlist Multi-Selection and Cut/Paste Drag-and-Drop for VLC 3.x (NVDA)
# Covered by the GNU General Public License.

from collections import namedtuple
from time import sleep, time
import re

import addonHandler
import api
import baseObject
import controlTypes
import IAccessibleHandler
import inputCore
from logHandler import log
import winUser

addonHandler.initTranslation()

# Mouse wheel & movement constants
_WHEEL_DELTA = 120
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79
_VK_LCONTROL = 0xA2
_VK_RCONTROL = 0xA3
_VK_LSHIFT = 0xA0
_VK_RSHIFT = 0xA1
_VK_LMENU = 0xA4
_VK_RMENU = 0xA5
_VK_UP = 0x26
_VK_DOWN = 0x28
_VK_HOME = 0x24
_VK_END = 0x23
_MODIFIER_KEYS = (_VK_LMENU, _VK_RMENU, _VK_LCONTROL, _VK_RCONTROL, _VK_LSHIFT, _VK_RSHIFT)
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_SIDEBAR_NODE_NAMES = ("media library", "my computer", "local network", "internet", "discs")


def _keyEventFlags(vk, keyUp=False):
	flags = _KEYEVENTF_EXTENDEDKEY if vk in (_VK_RCONTROL, _VK_RMENU, _VK_UP, _VK_DOWN) else 0
	if keyUp:
		flags |= _KEYEVENTF_KEYUP
	return flags


def _isKeyPhysicallyDown(vk):
	try:
		return bool(winUser.getAsyncKeyState(vk) & 0x8000)
	except Exception:
		return False


def _sendKeyEvent(vk, keyUp=False, scan=None):
	import ctypes
	if scan is None:
		scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0) & 0xFF
	winUser.keybd_event(vk, scan, _keyEventFlags(vk, keyUp=keyUp), 0)


def releaseModifierKeys():
	"""Releases Alt FIRST (while Ctrl is still down so Windows never activates the menu bar), then Ctrl and Shift."""
	for vk in _MODIFIER_KEYS:
		try:
			# Scan code 0 lets HeldModifiers tell these from keys the user releases
			_sendKeyEvent(vk, keyUp=True, scan=0)
		except Exception:
			pass


_MOVE_KEYS = (_VK_UP, _VK_DOWN, _VK_HOME, _VK_END)


class KeyRepeatPause(object):
	"""Pauses the automatic repeat of a held arrow key, Home or End, so that NVDA can finish an announcement.

	Every repeated key interrupts speech. Keys that the user presses again always get through.
	"""

	def __init__(self):
		self._down = set()
		self._pausedUntil = 0.0
		inputCore.decide_handleRawKey.register(self._onRawKey)

	def terminate(self):
		inputCore.decide_handleRawKey.unregister(self._onRawKey)

	def pause(self, seconds):
		self._pausedUntil = time() + seconds

	def _onRawKey(self, vkCode, scanCode, pressed):
		if scanCode == 0 or vkCode not in _MOVE_KEYS:
			return True
		if not pressed:
			self._down.discard(vkCode)
			return True
		if vkCode not in self._down:
			self._down.add(vkCode)
			self._pausedUntil = 0.0
			return True
		if time() < self._pausedUntil:
			return False
		if self._pausedUntil:
			# Let only one repeat through, until the command it runs pauses the repeat again
			self._pausedUntil = time() + 0.5
		return True


class HeldModifiers(object):
	"""Releases Ctrl, Shift and Alt for VLC while a track is dragged, and presses those still held again afterwards.

	The user can keep Ctrl+Shift down and move a track several times. Windows can't tell whether a key
	is still held after its release was simulated, so this watches the keyboard during the drag.
	Arrow keys, Home and End pressed during the drag are dropped, because they would move VLC's focus.
	"""

	def __init__(self):
		self._held = set()

	def _onRawKey(self, vkCode, scanCode, pressed):
		if scanCode == 0:
			# Simulated by this add-on
			return True
		if vkCode in _MODIFIER_KEYS:
			if pressed:
				self._held.add(vkCode)
				return False
			self._held.discard(vkCode)
			return True
		return not (pressed and vkCode in _MOVE_KEYS)

	def __enter__(self):
		inputCore.decide_handleRawKey.register(self._onRawKey)
		self._held.update(vk for vk in _MODIFIER_KEYS if _isKeyPhysicallyDown(vk))
		releaseModifierKeys()
		return self

	def __exit__(self, *excInfo):
		try:
			pressed = [vk for vk in _MODIFIER_KEYS if vk in self._held]
			for vk in pressed:
				_sendKeyEvent(vk, keyUp=False, scan=0)
			for vk in pressed:
				if vk not in self._held:
					# Released by the user just before it was pressed again here
					_sendKeyEvent(vk, keyUp=True, scan=0)
		finally:
			inputCore.decide_handleRawKey.unregister(self._onRawKey)
		return False


def sendPlainArrowKey(down=True):
	"""Sends a plain Up/Down arrow to VLC even while Left/Right Ctrl or Shift is held, then restores held modifiers."""
	mods = (_VK_LCONTROL, _VK_RCONTROL, _VK_LSHIFT, _VK_RSHIFT)
	heldMods = [vk for vk in mods if _isKeyPhysicallyDown(vk)]

	for vk in heldMods:
		try:
			_sendKeyEvent(vk, keyUp=True)
		except Exception:
			pass

	vkArrow = _VK_DOWN if down else _VK_UP
	_sendKeyEvent(vkArrow, keyUp=False)
	_sendKeyEvent(vkArrow, keyUp=True)
	sleep(0.015)

	# Restore modifiers that were held before our synthetic KEYUP so keeping Ctrl/Shift held
	# continues working for subsequent Ctrl+Space / Ctrl+Down / Shift+Down presses!
	for vk in heldMods:
		try:
			_sendKeyEvent(vk, keyUp=False)
		except Exception:
			pass


_TRACK_ITEM_ROLES = (
	controlTypes.Role.TREEVIEWITEM,
	controlTypes.Role.LISTITEM,
	controlTypes.Role.TABLECELL,
	controlTypes.Role.TABLEROW,
)
_TRACK_CONTAINER_ROLES = (
	controlTypes.Role.TREEVIEW,
	controlTypes.Role.LIST,
	controlTypes.Role.TABLE,
)


_ROLE_SYSTEM_COLUMNHEADER = 25
_STATE_SYSTEM_UNAVAILABLE_ON_SCREEN = 0x8000 | 0x10000  # invisible or offscreen
_STATE_SYSTEM_FOCUSED = 0x4
_Rect = namedtuple("_Rect", ("left", "top", "width", "height"))


def _getColumnCount(tree):
	"""Returns how many columns the playlist table has, or 0 if it has no column headers.

	VLC exposes one header and one cell per track for every column (13 in VLC 3), also for hidden columns.
	"""
	try:
		ia = tree.IAccessibleObject
		total = ia.accChildCount
		count = 0
		while count < total:
			child = IAccessibleHandler.accChild(ia, count + 1)
			if not child or child[0].accRole(child[1]) != _ROLE_SYSTEM_COLUMNHEADER:
				break
			count += 1
		return count
	except Exception:
		return 0


class _TrackRow(object):
	"""One playlist track, read directly from VLC.

	Creating an NVDAObject for each of the 13 cells of every track takes far too long in big playlists.
	"""

	role = controlTypes.Role.TREEVIEWITEM
	value = None
	firstChild = None

	def __init__(self, tree, firstCell, colCount):
		self._tree = tree
		self._firstCell = firstCell
		self._colCount = colCount
		self._name = None
		self._location = None

	def _getCell(self, column):
		return IAccessibleHandler.accChild(self._tree, self._firstCell + column)

	@staticmethod
	def _readLocation(cell):
		try:
			return _Rect(*cell[0].accLocation(cell[1]))
		except Exception:
			return _Rect(0, 0, 0, 0)

	@property
	def name(self):
		if self._name is None:
			try:
				ia, child = self._getCell(0)
				self._name = ia.accName(child) or ""
			except Exception:
				self._name = ""
		return self._name

	@property
	def location(self):
		if self._location is None:
			self._location = self._readLocation(self._getCell(0))
		return self._location

	@property
	def states(self):
		try:
			ia, child = self._getCell(0)
			if ia.accState(child) & _STATE_SYSTEM_UNAVAILABLE_ON_SCREEN:
				return {controlTypes.State.INVISIBLE}
		except Exception:
			return {controlTypes.State.INVISIBLE}
		return set()

	@property
	def duration(self):
		for column in range(1, self._colCount):
			cell = self._getCell(column)
			if not cell or self._readLocation(cell).width <= 0:
				continue
			try:
				text = (cell[0].accName(cell[1]) or "").strip()
			except Exception:
				continue
			if _DURATION_RE.match(text):
				return text
		return ""

	@property
	def hasFocus(self):
		"""Whether the keyboard focus is on any cell of this track."""
		for column in range(self._colCount):
			try:
				ia, child = self._getCell(column)
				if ia.accState(child) & _STATE_SYSTEM_FOCUSED:
					return True
			except Exception:
				continue
		return False

	def setFocus(self):
		try:
			ia, child = self._getCell(0)
			ia.accSelect(1, child)
		except Exception:
			pass


def _readTrackRows(tree):
	"""Returns one _TrackRow per track, or [] if tree isn't VLC's playlist table."""
	colCount = _getColumnCount(tree)
	if not colCount:
		return []
	try:
		ia = tree.IAccessibleObject
		cellCount = ia.accChildCount - colCount
	except Exception:
		return []
	if cellCount <= 0 or cellCount % colCount:
		return []
	return _sortVisibleRowsByTop([
		_TrackRow(ia, firstCell, colCount)
		for firstCell in range(colCount + 1, colCount + cellCount + 1, colCount)
	])


def isTracksTable(tree):
	"""Returns True when tree is VLC's tracks table. Unlike the sources list, it has several columns."""
	return bool(tree) and _getColumnCount(tree) > 1


def getFocusedRowIndex(rows, guess=-1):
	"""Returns the index of the track that has the keyboard focus in VLC, or -1. guess is checked first."""
	if 0 <= guess < len(rows) and rows[guess].hasFocus:
		return guess
	for idx, row in enumerate(rows):
		if idx != guess and row.location.height > 0 and row.hasFocus:
			return idx
	return -1


def focusRow(tree, row):
	"""Clicks the track at index row to focus it, because VLC ignores accessibility requests to focus a track."""
	rows = getFreshPlaylistRows(tree)
	if not 0 <= row < len(rows):
		return False
	if rows[row].hasFocus:
		return True
	vpBounds = getViewportBounds(tree)
	if not isRowVisibleInViewport(rows[row], vpBounds):
		rows = _scrollToRow(tree, row, vpBounds) if vpBounds else None
		if not rows:
			return False
	loc = rows[row].location
	# Away from where drags start, so that VLC never sees a double click, which would play the track
	x = loc.left + min(60, max(20, loc.width // 3)) + 32
	_moveMouseAbsolute(x, loc.top + loc.height // 2)
	winUser.mouse_event(winUser.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
	winUser.mouse_event(winUser.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
	deadline = time() + 0.3
	while time() < deadline:
		sleep(0.02)
		if rows[row].hasFocus:
			return True
	return False


def isAtPlaylistEdge(item, down):
	"""Returns whether the focus is on the last (down) or first track, or None if that can't be determined.

	This runs on every arrow key, so it only reads the first and last track. It asks VLC where the focus is,
	because NVDA's focus object lags behind when an arrow key is held down.
	"""
	try:
		tree = getTrackContainerForItem(item)
		colCount = _getColumnCount(tree) if tree else 0
		if not colCount:
			return None
		ia = tree.IAccessibleObject
		rowCount, extra = divmod(ia.accChildCount - colCount, colCount)
		if rowCount < 1 or extra:
			return None
		first = _TrackRow(ia, colCount + 1, colCount)
		row = _TrackRow(ia, colCount * rowCount + 1, colCount) if down else first
		if not row.hasFocus:
			return False
		# VLC can report tracks in the wrong order after a move, so check the position on screen as well.
		header, headerChild = IAccessibleHandler.accChild(ia, 1)
		_left, headerTop, _width, headerHeight = header.accLocation(headerChild)
		firstTop = headerTop + headerHeight
		loc = row.location
		if loc.height <= 0:
			return None
		if not down:
			return True if abs(loc.top - firstTop) <= 4 else None
		if first.location.height > 0 and abs(first.location.top - firstTop) <= 4:
			return True if abs(loc.top - (firstTop + (rowCount - 1) * loc.height)) <= 4 else None
		return True
	except Exception:
		log.debugWarning("VLC playlist: could not find the focused track", exc_info=True)
		return None


def isSourcesSidebarTree(obj):
	"""Returns True when obj looks like VLC's left Sources sidebar tree (Media Library, My Computer, etc.)."""
	if not obj:
		return False
	if _getColumnCount(obj) > 1:
		# Only the tracks list has several columns
		return False
	try:
		checked = 0
		for child in obj.children:
			if child.role in _TRACK_ITEM_ROLES:
				name = (child.name or "").strip().lower()
				if name in _SIDEBAR_NODE_NAMES:
					return True
				checked += 1
				if checked >= 12:
					break
	except Exception:
		pass
	return False


def _isSourcesSidebarTree(obj):
	return isSourcesSidebarTree(obj)


def isPlaylistTrackContainer(obj):
	"""Returns True when obj is VLC's playlist tracks TREEVIEW/LIST/TABLE (not the sidebar Sources tree)."""
	if not obj:
		return False
	try:
		if obj.windowText == u"StandardPLPanelClassWindow":
			return True
		if obj.role not in _TRACK_CONTAINER_ROLES:
			return False
		if isSourcesSidebarTree(obj):
			return False
		# Exclude trees inside Preferences / settings / Open dialogs
		fg = api.getForegroundObject()
		if fg and fg.role == controlTypes.Role.DIALOG:
			return False
		return True
	except Exception:
		pass
	return False


def getTrackContainerForItem(obj):
	"""Walks up from obj (up to 6 levels) to find VLC's playlist tracks TREEVIEW/LIST/TABLE."""
	cur = obj
	for _depth in range(6):
		if not cur:
			break
		if cur.role in _TRACK_CONTAINER_ROLES or cur.windowText == u"StandardPLPanelClassWindow":
			if isPlaylistTrackContainer(cur):
				return cur
			# Hit the sidebar Sources tree or a dialog tree — stop walking up
			return None
		try:
			cur = cur.parent
		except Exception:
			break
	return None


def isInSourcesSidebar(obj):
	"""Returns True when obj is inside VLC's left Sources sidebar tree."""
	cur = obj
	for _depth in range(6):
		if not cur:
			break
		if cur.role in _TRACK_CONTAINER_ROLES:
			return isSourcesSidebarTree(cur)
		try:
			cur = cur.parent
		except Exception:
			break
	return False


def _getHeaderHeight(tree):
	"""Returns the pixel height of the column header inside PlTreeView, or 0."""
	try:
		if _getColumnCount(tree):
			ia, childID = IAccessibleHandler.accChild(tree.IAccessibleObject, 1)
			return ia.accLocation(childID)[3]
	except Exception:
		pass
	try:
		for child in tree.children:
			if child.role in (controlTypes.Role.HEADER, controlTypes.Role.TABLECOLUMNHEADER):
				loc = child.location
				if loc and loc.height > 0:
					return loc.height
			elif child.role == controlTypes.Role.LIST:
				first = child.firstChild
				if first and first.role == controlTypes.Role.TABLECOLUMNHEADER:
					loc = child.location
					if loc and loc.height > 0:
						return loc.height
	except Exception:
		pass
	return 0


def getViewportBounds(tree):
	"""Returns (left, top, right, bottom) of the visible track rows viewport inside tree."""
	loc = tree.location
	if not loc or loc.width <= 0 or loc.height <= 0:
		return None
	headerH = _getHeaderHeight(tree)
	vpLeft = loc.left + 2
	vpTop = loc.top + headerH + 1
	vpRight = loc.left + loc.width - 2
	vpBottom = loc.top + loc.height - 2
	if vpBottom <= vpTop:
		vpTop = loc.top + 2
		vpBottom = loc.top + loc.height - 2
	return (vpLeft, vpTop, vpRight, vpBottom)


def isRowVisibleInViewport(rowObj, vpBounds):
	"""Returns True when rowObj has a valid screen rect inside the tree viewport."""
	if not rowObj or not vpBounds:
		return False
	try:
		if controlTypes.State.INVISIBLE in rowObj.states or controlTypes.State.OFFSCREEN in rowObj.states:
			return False
		loc = rowObj.location
		if not loc or loc.width <= 0 or loc.height <= 0:
			return False
		_vpLeft, vpTop, _vpRight, vpBottom = vpBounds
		midY = loc.top + (loc.height // 2)
		return (midY >= vpTop and midY <= vpBottom)
	except Exception:
		return False


def _extractRowsFromChildren(children):
	"""Extracts column-0 track row objects from a list of sibling NVDAObjects."""
	if not children:
		return []

	# Case 1: TABLEROW children (each row is a single TABLEROW object)
	tableRows = [ch for ch in children if ch.role == controlTypes.Role.TABLEROW]
	if tableRows:
		return _sortVisibleRowsByTop(tableRows)

	# Case 2: TREEVIEWITEM / LISTITEM / TABLECELL children
	items = [
		ch for ch in children
		if ch.role in (
			controlTypes.Role.TREEVIEWITEM,
			controlTypes.Role.LISTITEM,
			controlTypes.Role.TABLECELL,
		)
	]
	if not items:
		return []

	# Detect whether Qt5 exposes individual multi-column cells as sibling items
	headerCount = len([ch for ch in children if ch.role == controlTypes.Role.TABLECOLUMNHEADER])
	if headerCount and len(items) % headerCount == 0:
		# Hidden columns have cells too, so counting the visible cells isn't enough
		return _sortVisibleRowsByTop(items[::headerCount])
	colCount = 1
	firstVisIdx = -1
	for i, it in enumerate(items):
		try:
			loc = it.location
			if loc and loc.width > 0 and loc.height > 0:
				firstVisIdx = i
				break
		except Exception:
			continue

	if firstVisIdx >= 0:
		baseLoc = items[firstVisIdx].location
		if baseLoc and baseLoc.height > 0:
			count = 1
			prevLeft = baseLoc.left
			j = firstVisIdx + 1
			while j < len(items):
				try:
					loc = items[j].location
					if loc and loc.width > 0 and loc.height > 0:
						if abs(loc.top - baseLoc.top) <= 2 and loc.left > prevLeft:
							count += 1
							prevLeft = loc.left
							j += 1
							continue
				except Exception:
					pass
				break
			if count > 1:
				colCount = count

	if colCount > 1:
		return _sortVisibleRowsByTop(items[::colCount])
	return _sortVisibleRowsByTop(items)


def getPlaylistRows(tree, focusedItem=None):
	"""Returns an ordered list of column-0 track NVDAObjects (one per playlist row)."""
	if not tree:
		return []

	rows = _readTrackRows(tree)
	if rows:
		return rows

	# If we have a focused track item, prefer its direct parent's siblings (handles nested root nodes/panes)
	if focusedItem and focusedItem != tree and focusedItem.role in _TRACK_ITEM_ROLES:
		try:
			parent = focusedItem.parent
			if parent:
				if parent.role == controlTypes.Role.TABLEROW and parent.parent:
					parent = parent.parent
				rows = _extractRowsFromChildren(list(parent.children))
				if rows:
					return rows
		except Exception:
			pass

	try:
		children = list(tree.children)
	except Exception:
		return []

	rows = _extractRowsFromChildren(children)
	# If tree wraps tracks inside a single root node (e.g. a single TREEVIEWITEM holding child tracks)
	if len(rows) == 1:
		try:
			subRows = _extractRowsFromChildren(list(rows[0].children))
			if subRows:
				return subRows
		except Exception:
			pass
	if rows:
		return rows

	# Fallback: step one level into a non-header child container
	for ch in children:
		if ch.role not in (controlTypes.Role.HEADER, controlTypes.Role.TABLECOLUMNHEADER, controlTypes.Role.SCROLLBAR):
			try:
				subRows = _extractRowsFromChildren(list(ch.children))
				if subRows:
					return subRows
			except Exception:
				continue
	return []


_DURATION_RE = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")


def getRowCellsOnSameRow(obj):
	"""Returns sibling cells sharing obj's exact visual row (left-to-right), using only immediate prev/next hops."""
	if not obj:
		return []
	try:
		baseLoc = obj.location
	except Exception:
		return []
	if not baseLoc or baseLoc.height <= 0:
		return []
	baseMidY = baseLoc.top + (baseLoc.height // 2)

	leftCells = []
	cur = obj
	for _ in range(8):
		try:
			prevObj = cur.previous
		except Exception:
			break
		if not prevObj or prevObj.role not in _TRACK_ITEM_ROLES:
			break
		try:
			loc = prevObj.location
			if loc and loc.height > 0 and abs((loc.top + (loc.height // 2)) - baseMidY) <= 3:
				leftCells.append(prevObj)
				cur = prevObj
				continue
		except Exception:
			pass
		break
	leftCells.reverse()

	rightCells = []
	cur = obj
	for _ in range(8):
		try:
			nextObj = cur.next
		except Exception:
			break
		if not nextObj or nextObj.role not in _TRACK_ITEM_ROLES:
			break
		try:
			loc = nextObj.location
			if loc and loc.height > 0 and abs((loc.top + (loc.height // 2)) - baseMidY) <= 3:
				rightCells.append(nextObj)
				cur = nextObj
				continue
		except Exception:
			pass
		break

	return leftCells + [obj] + rightCells


def getRowTitleAndDuration(obj):
	"""Returns (title, duration) for any focused cell in VLC's multi-column playlist row."""
	if isinstance(obj, _TrackRow):
		return (getRowTitle(obj), obj.duration)
	cells = getRowCellsOnSameRow(obj)
	if len(cells) <= 1:
		return (getRowTitle(obj), "")

	# Leftmost non-empty cell is the track title; find duration cell (MM:SS or HH:MM:SS)
	texts = [getRowTitle(c) for c in cells]
	title = ""
	duration = ""
	for i, txt in enumerate(texts):
		if not txt:
			continue
		if _DURATION_RE.match(txt) and not duration:
			duration = txt
		elif not title:
			title = txt
	if not title and texts:
		title = texts[0]
	return (title, duration)


def getRowTitle(rowObj):
	"""Returns the spoken display title for a playlist row."""
	if not rowObj:
		return ""
	name = (rowObj.name or "").strip()
	if name:
		return name
	val = (getattr(rowObj, "value", "") or "").strip()
	if val:
		return val
	try:
		first = rowObj.firstChild
		if first and first.name and first.name.strip():
			return first.name.strip()
	except Exception:
		pass
	return ""


def getRowIndexForItem(tree, obj, rows=None):
	"""Returns the 0-based row index of obj inside tree, or -1 if not found."""
	if not tree or not obj:
		return -1
	if rows is None:
		rows = getPlaylistRows(tree, focusedItem=obj)
	if not rows:
		return -1

	objLoc = None
	try:
		objLoc = obj.location
	except Exception:
		objLoc = None
	objName = getRowTitle(obj)

	# Pass 1 (Most reliable in Qt5 MSAA): match by vertical screen coordinate!
	# Every visible row in VLC's vertical playlist has a unique location.top,
	# whereas Qt5 IAccessible items all share IAccessibleChildID == 0 (CHILDID_SELF).
	if objLoc and objLoc.height > 0:
		objMidY = objLoc.top + (objLoc.height // 2)
		bestIdx = -1
		bestDist = 999999
		for idx, row in enumerate(rows):
			try:
				rLoc = row.location
				if rLoc and rLoc.height > 0:
					dist = abs((rLoc.top + (rLoc.height // 2)) - objMidY)
					if dist <= max(4, objLoc.height // 2) and dist < bestDist:
						bestDist = dist
						bestIdx = idx
			except Exception:
				continue
		if bestIdx >= 0:
			return bestIdx

	# Pass 2: Check which row currently has the FOCUSED state (handles scrolled/unlocated items)
	for idx, row in enumerate(rows):
		try:
			if controlTypes.State.FOCUSED in row.states:
				if not objName or getRowTitle(row) == objName:
					return idx
		except Exception:
			continue

	# Pass 3: Match non-zero simple child IDs ONLY (never match CHILDID_SELF == 0!)
	objChildId = getattr(obj, "IAccessibleChildID", 0) or 0
	if objChildId > 0:
		for idx, row in enumerate(rows):
			if (getattr(row, "IAccessibleChildID", 0) or 0) == objChildId:
				return idx

	# Pass 4: Match by exact non-empty track title
	if objName:
		for idx, row in enumerate(rows):
			if getRowTitle(row) == objName:
				return idx

	return -1


def _moveMouseAbsolute(x, y):
	"""Moves the cursor using both SetCursorPos and absolute MOUSEEVENTF_MOVE (required for Qt5 OLE DoDragDrop)."""
	import ctypes
	user32 = ctypes.windll.user32
	vLeft = user32.GetSystemMetrics(_SM_XVIRTUALSCREEN)
	vTop = user32.GetSystemMetrics(_SM_YVIRTUALSCREEN)
	vWidth = user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN) or 1920
	vHeight = user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN) or 1080
	absX = int(((int(x) - vLeft) * 65535) / max(1, vWidth - 1))
	absY = int(((int(y) - vTop) * 65535) / max(1, vHeight - 1))
	winUser.setCursorPos(int(x), int(y))
	winUser.mouse_event(
		_MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK,
		absX,
		absY,
		0,
		0,
	)


_dragToggleOffset = 0


def _performMouseDrag(srcX, srcY, dstX, dstY):
	"""Performs a single-press Win32 mouse drag from (srcX, srcY) to (dstX, dstY) without triggering double-click."""
	global _dragToggleOffset
	# Ensure Ctrl/Shift from Ctrl+Shift+V are released so Qt5 performs MoveAction (not CopyAction)
	releaseModifierKeys()
	sleep(0.03)

	# Alternate X by 16px across consecutive drags so rapid multi-item moves never fall within
	# Windows' 4px double-click rectangle (which would cause VLC to double-click and start playing!).
	_dragToggleOffset = 16 if _dragToggleOffset == 0 else 0
	dragSrcX = int(srcX) + _dragToggleOffset

	# Single LEFTDOWN selects the row in Qt5 and starts drag (never click twice at the same spot!)
	_moveMouseAbsolute(dragSrcX, srcY)
	sleep(0.03)
	winUser.mouse_event(winUser.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
	sleep(0.05)

	# Move past Qt5's startDragDistance (~10px) so Qt5 enters QDrag::exec() / OLE DoDragDrop
	dyTotal = dstY - srcY
	kickY = srcY + (16 if dyTotal >= 0 else -16)
	_moveMouseAbsolute(dragSrcX, kickY)
	sleep(0.06)

	# Interpolate smoothly to destination drop zone so OLE DoDragDrop tracks every move
	steps = 8
	for s in range(1, steps + 1):
		frac = float(s) / float(steps)
		curX = int(dragSrcX + (dstX - dragSrcX) * frac)
		curY = int(kickY + (dstY - kickY) * frac)
		_moveMouseAbsolute(curX, curY)
		sleep(0.02)

	# Hold briefly at exact drop edge so Qt5 paints the AboveItem/BelowItem drop indicator
	_moveMouseAbsolute(dstX, dstY)
	sleep(0.08)

	# Release left mouse button to drop and allow Qt5 PlaylistModel + MSAA layout to settle
	winUser.mouse_event(winUser.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
	sleep(0.1)


def _scrollTree(vpBounds, notches, settle=0.06):
	"""Scrolls the playlist tree viewport using mouse wheel (positive=up, negative=down)."""
	if not vpBounds:
		return
	vpLeft, vpTop, vpRight, vpBottom = vpBounds
	cx = (vpLeft + vpRight) // 2
	cy = (vpTop + vpBottom) // 2
	winUser.setCursorPos(int(cx), int(cy))
	sleep(0.01)
	winUser.mouse_event(winUser.MOUSEEVENTF_WHEEL, 0, 0, int(notches * _WHEEL_DELTA), 0)
	sleep(settle)


def _scrollPage(vpBounds, visIndices, distance, direction):
	"""Scrolls towards a track that is distance rows off screen, keeping the track at the edge on screen."""
	# One notch scrolls 3 tracks
	notches = min((distance + 2) // 3, (len(visIndices) - 2) // 3)
	for _notch in range(max(1, notches)):
		_scrollTree(vpBounds, direction, settle=0.01)
	sleep(0.05)


def _scrollToRow(tree, row, vpBounds):
	"""Scrolls until the track at index row is on screen. Returns the rows read afterwards, or None."""
	lastTop = None
	for _step in range(60):
		rows = getFreshPlaylistRows(tree)
		if row >= len(rows):
			return None
		visible = [i for i, r in enumerate(rows) if isRowVisibleInViewport(r, vpBounds)]
		if not visible:
			return None
		if row in visible:
			return rows
		if visible[0] == lastTop:
			# The list doesn't scroll any further
			return None
		lastTop = visible[0]
		distance = visible[0] - row if row < visible[0] else row - visible[-1]
		# One notch scrolls 3 tracks
		for _notch in range(min(20, (distance + 2) // 3)):
			_scrollTree(vpBounds, 1 if row < visible[0] else -1, settle=0.01)
		sleep(0.05)
	return None


def _dragVisibleRow(srcObj, dstObj, placeAfter=False, vpBounds=None, isLastRow=False):
	"""Drags a visible srcObj and drops it above (or below) visible dstObj."""
	srcLoc = srcObj.location
	dstLoc = dstObj.location
	if not srcLoc or not dstLoc or srcLoc.height <= 0 or dstLoc.height <= 0:
		return False

	srcX = srcLoc.left + min(60, max(20, srcLoc.width // 3))
	srcY = srcLoc.top + (srcLoc.height // 2)
	dstX = dstLoc.left + min(60, max(20, dstLoc.width // 3))

	# Qt5 QAbstractItemView uses a ~2px top/bottom margin for AboveItem / BelowItem drop indicator.
	# For the last row when empty viewport space exists below it, dropping slightly below the row
	# hits Qt5's OnViewport append zone reliably.
	if placeAfter:
		if isLastRow and vpBounds and (dstLoc.top + dstLoc.height + 6) < vpBounds[3]:
			dstY = dstLoc.top + dstLoc.height + 4
		else:
			dstY = dstLoc.top + dstLoc.height - 1
	else:
		dstY = dstLoc.top + 1

	_performMouseDrag(srcX, srcY, dstX, dstY)
	return True


def getFreshPlaylistRows(tree):
	"""Like getPlaylistRows, but reads the playlist from VLC again.

	NVDA caches children, names and locations until the running script ends. Without dropping that cache,
	a script that moves a track keeps seeing the order from before the move.
	"""
	baseObject.AutoPropertyObject.invalidateCaches()
	return getPlaylistRows(tree)


def _getTitles(rows):
	return [getRowTitle(row) for row in rows]


def _titlesAfterMove(titles, srcRow, dstRow, placeAfter=False):
	"""Returns the order that titles should have once srcRow is dropped before (or after) dstRow."""
	expected = list(titles)
	title = expected.pop(srcRow)
	insertAt = dstRow - 1 if srcRow < dstRow else dstRow
	if placeAfter:
		insertAt += 1
	expected.insert(insertAt, title)
	return expected


def _isDirectlyNextTo(rows, title, dstTitle, placeAfter=False):
	"""Returns True when a track called title is on screen directly above (or below) one called dstTitle.

	After a move VLC can report tracks in the wrong order or twice, but their screen positions are right.
	"""
	if not title or not dstTitle or title == dstTitle:
		return False
	tops = []
	dstRects = []
	for row in rows:
		name = getRowTitle(row)
		if name not in (title, dstTitle):
			continue
		loc = row.location
		if not loc or loc.height <= 0:
			continue
		if name == title:
			tops.append(loc.top)
		else:
			dstRects.append(loc)
	for loc in dstRects:
		wanted = loc.top + loc.height if placeAfter else loc.top - loc.height
		if any(abs(top - wanted) <= 3 for top in tops):
			return True
	return False


def _isAtTop(rows, title, top):
	"""Returns True when a track called title is on screen at the vertical position top."""
	for row in rows:
		if title and getRowTitle(row) == title:
			loc = row.location
			if loc and loc.height > 0 and abs(loc.top - top) <= 3:
				return True
	return False


def _dragAndVerify(tree, rows, srcRow, dstRow, placeAfter=False, vpBounds=None):
	"""Drags srcRow before (or after) dstRow, waits for VLC to reorder and returns whether it did so correctly."""
	before = _getTitles(rows)
	expected = _titlesAfterMove(before, srcRow, dstRow, placeAfter)
	dropRow, dropAfter = dstRow, placeAfter
	# When placing below a non-last row, dropping AboveItem on the next row
	# is 100% equivalent and uses the most reliable Qt5 drop zone.
	if (
		placeAfter
		and dstRow + 1 < len(rows)
		and dstRow + 1 != srcRow
		and isRowVisibleInViewport(rows[dstRow + 1], vpBounds)
	):
		dropRow, dropAfter = dstRow + 1, False
	if not _dragVisibleRow(
		rows[srcRow],
		rows[dropRow],
		placeAfter=dropAfter,
		vpBounds=vpBounds,
		isLastRow=(dropRow == len(rows) - 1),
	):
		return False
	if expected == before:
		# Tracks with the same title: the result can't be told apart
		return True
	# VLC reorders in the background. Never drag again before it had time to finish,
	# because a second drag would move whichever track is in that row by then.
	srcTitle, dstTitle = before[srcRow], before[dstRow]
	canCheckNeighbour = not _isDirectlyNextTo(rows, srcTitle, dstTitle, placeAfter)
	dstLoc = rows[dstRow].location
	newRow = (dstRow - 1 if srcRow < dstRow else dstRow) + (1 if placeAfter else 0)
	newTop = dstLoc.top + (newRow - dstRow) * dstLoc.height
	canCheckTop = not _isAtTop(rows, srcTitle, newTop)
	deadline = time() + 1.0
	previous = None
	while True:
		rows = getFreshPlaylistRows(tree)
		titles = _getTitles(rows)
		if titles == expected:
			return True
		if canCheckNeighbour and _isDirectlyNextTo(rows, srcTitle, dstTitle, placeAfter):
			return True
		if canCheckTop and _isAtTop(rows, srcTitle, newTop):
			return True
		if titles != before and len(titles) == len(before) and titles == previous:
			break
		if time() >= deadline:
			break
		previous = titles
		sleep(0.05)
	log.info(
		"VLC playlist: dragging row %d %s row %d gave a different order (changed: %s)",
		srcRow,
		"below" if placeAfter else "above",
		dstRow,
		titles != before,
	)
	return False


def moveSingleRow(tree, srcRow, dstRow, placeAfter=False):
	"""Moves a single row from srcRow to before (or after) dstRow, auto-scrolling if off-screen.
	Returns True only when the playlist shows the row in its new place."""
	if srcRow == dstRow:
		return True
	if not placeAfter and srcRow == dstRow - 1:
		# Already directly above dstRow
		return True
	if placeAfter and srcRow == dstRow + 1:
		# Already directly below dstRow
		return True

	curSrc = srcRow
	curDst = dstRow
	maxHops = 25

	for _hop in range(maxHops):
		rows = getFreshPlaylistRows(tree)
		if not rows or curSrc < 0 or curSrc >= len(rows) or curDst < 0 or curDst >= len(rows):
			return False

		vpBounds = getViewportBounds(tree)
		if not vpBounds:
			return False

		if not isRowVisibleInViewport(rows[curSrc], vpBounds):
			rows = _scrollToRow(tree, curSrc, vpBounds)
			if not rows:
				return False

		dstObj = rows[curDst]
		if isRowVisibleInViewport(dstObj, vpBounds):
			return _dragAndVerify(tree, rows, curSrc, curDst, placeAfter=placeAfter, vpBounds=vpBounds)

		# Destination is off-screen: step-drag to viewport edge, scroll, and continue
		visIndices = [i for i, r in enumerate(rows) if isRowVisibleInViewport(r, vpBounds)]
		if not visIndices:
			return False

		if curDst > visIndices[-1]:
			edgeIdx = visIndices[-1]
			if curSrc != edgeIdx:
				if not _dragAndVerify(tree, rows, curSrc, edgeIdx, placeAfter=True, vpBounds=vpBounds):
					return False
				curSrc = edgeIdx
			_scrollPage(vpBounds, visIndices, curDst - visIndices[-1], -1)
		elif curDst < visIndices[0]:
			edgeIdx = visIndices[0]
			if curSrc != edgeIdx:
				if not _dragAndVerify(tree, rows, curSrc, edgeIdx, placeAfter=False, vpBounds=vpBounds):
					return False
				curSrc = edgeIdx
			_scrollPage(vpBounds, visIndices, visIndices[0] - curDst, 1)
		else:
			return False

	return False


def _rowSignature(rowObj):
	"""Returns (title, duration) signature for reliably re-locating a track after a Qt5 reorder."""
	return getRowTitleAndDuration(rowObj)


def _findRowBySignature(rows, sig, preferIdx=-1):
	"""Finds the index in rows matching (title, duration) closest to preferIdx."""
	title, dur = sig
	exactMatches = []
	titleMatches = []
	for idx, row in enumerate(rows):
		if isinstance(row, _TrackRow) and getRowTitle(row) != title:
			# Reading the duration takes longer, so only do it when the title matches
			continue
		rTitle, rDur = _rowSignature(row)
		if rTitle == title and rDur == dur:
			exactMatches.append(idx)
		elif title and rTitle == title:
			titleMatches.append(idx)

	candidates = exactMatches or titleMatches
	if not candidates:
		return -1
	if preferIdx < 0 or len(candidates) == 1:
		return candidates[0]
	return min(candidates, key=lambda i: abs(i - preferIdx))


def _sortVisibleRowsByTop(rows):
	"""Returns rows with visible entries ordered strictly by visual location.top (fixes stale Qt5 MSAA child order)."""
	if not rows:
		return []
	visPositions = []
	visEntries = []
	for i, r in enumerate(rows):
		try:
			loc = r.location
			if loc and loc.width > 0 and loc.height > 0:
				visPositions.append(i)
				visEntries.append((loc.top, i, r))
		except Exception:
			pass
	if len(visEntries) <= 1:
		return rows
	visEntries.sort(key=lambda item: (item[0], item[1]))
	ordered = list(rows)
	for pos, (_top, _origIdx, rObj) in zip(visPositions, visEntries):
		ordered[pos] = rObj
	return ordered


def moveMultipleRows(tree, cutRows, targetRow, placeAfter=False):
	"""Moves one or more cut rows in their original relative order to before/after targetRow.

	Re-locates each cut item and the destination anchor by (title, duration) + visual row order
	after every drop so Qt5 MSAA index/order shifts never break multi-item moves.

	Returns (movedCount, finalFocusRow, failedCount).
	"""
	if not tree or not cutRows:
		return (0, targetRow, 0)

	initialRows = getFreshPlaylistRows(tree)
	if not initialRows or targetRow < 0 or targetRow >= len(initialRows):
		return (0, targetRow, 0)

	# Snapshot (origIdx, (title, duration)) for every cut item and the anchor item
	uniqueIndices = sorted(set(r for r in cutRows if 0 <= r < len(initialRows) and r != targetRow))
	if not uniqueIndices:
		return (0, targetRow, 0)

	cutSpecs = [(idx, _rowSignature(initialRows[idx])) for idx in uniqueIndices]
	anchorIdx = targetRow
	anchorSig = _rowSignature(initialRows[targetRow])
	movedCount = 0
	doneCount = 0
	finalFocus = targetRow

	for stepNum, (expectedSrc, srcSig) in enumerate(cutSpecs):
		rows = getFreshPlaylistRows(tree)
		if not rows:
			break

		srcIdx = _findRowBySignature(rows, srcSig, preferIdx=expectedSrc)
		dstIdx = _findRowBySignature(rows, anchorSig, preferIdx=anchorIdx)

		log.debug(
			"VLC playlist move step %d: src=%r(idx=%d) -> %s dst=%r(idx=%d) total=%d",
			stepNum,
			srcSig,
			srcIdx,
			"after" if placeAfter else "before",
			anchorSig,
			dstIdx,
			len(rows),
		)

		if srcIdx < 0 or dstIdx < 0:
			break
		if srcIdx == dstIdx:
			continue

		alreadyInPlace = (not placeAfter and srcIdx == dstIdx - 1) or (placeAfter and srcIdx == dstIdx + 1)
		if not alreadyInPlace:
			moved = False
			for _attempt in range(3):
				if moveSingleRow(tree, srcIdx, dstIdx, placeAfter=placeAfter):
					moved = True
					break
				# Find both tracks again: a failed drag can leave the track in another row
				rows = getFreshPlaylistRows(tree)
				srcIdx = _findRowBySignature(rows, srcSig, preferIdx=srcIdx)
				dstIdx = _findRowBySignature(rows, anchorSig, preferIdx=dstIdx)
				if srcIdx < 0 or dstIdx < 0:
					break
				if srcIdx == (dstIdx + 1 if placeAfter else dstIdx - 1):
					moved = True
					break
			if not moved:
				break
			movedCount += 1
		doneCount += 1

		# Re-locate moved item & anchor after drop to keep exact state for the next item
		afterRows = getFreshPlaylistRows(tree)
		movedNowIdx = _findRowBySignature(afterRows, srcSig, preferIdx=dstIdx)
		if movedNowIdx >= 0:
			finalFocus = movedNowIdx

		if placeAfter:
			# For paste-below, the item we JUST moved becomes the new anchor so the next item
			# lands immediately below it (preserving original order: anchor, item1, item2, ...)
			anchorSig = srcSig
			anchorIdx = movedNowIdx if movedNowIdx >= 0 else dstIdx
		else:
			# For paste-above, keep inserting before the original anchor so items land in order:
			# item1, item2, ..., anchor
			newAnchorIdx = _findRowBySignature(afterRows, anchorSig, preferIdx=dstIdx)
			if newAnchorIdx >= 0:
				anchorIdx = newAnchorIdx

	return (movedCount, finalFocus, len(cutSpecs) - doneCount)
