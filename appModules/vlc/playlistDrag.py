# -*- coding: UTF-8 -*-

# Accessible Playlist Multi-Selection and Cut/Paste Drag-and-Drop for VLC 3.x (NVDA)
# Covered by the GNU General Public License.

from time import sleep
import re

import addonHandler
import api
import controlTypes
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


def _sendKeyEvent(vk, keyUp=False):
	import ctypes
	scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0) & 0xFF
	winUser.keybd_event(vk, scan, _keyEventFlags(vk, keyUp=keyUp), 0)


def releaseModifierKeys():
	"""Releases Alt FIRST (while Ctrl is still down so Windows never activates the menu bar), then Ctrl and Shift."""
	for vk in (_VK_LMENU, _VK_RMENU, _VK_LCONTROL, _VK_RCONTROL, _VK_LSHIFT, _VK_RSHIFT):
		try:
			_sendKeyEvent(vk, keyUp=True)
		except Exception:
			pass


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


def isSourcesSidebarTree(obj):
	"""Returns True when obj looks like VLC's left Sources sidebar tree (Media Library, My Computer, etc.)."""
	if not obj:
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
		for child in tree.children:
			if child.role in (controlTypes.Role.HEADER, controlTypes.Role.COLUMNHEADER):
				loc = child.location
				if loc and loc.height > 0:
					return loc.height
			elif child.role == controlTypes.Role.LIST:
				first = child.firstChild
				if first and first.role == controlTypes.Role.COLUMNHEADER:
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
		if ch.role not in (controlTypes.Role.HEADER, controlTypes.Role.COLUMNHEADER, controlTypes.Role.SCROLLBAR):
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
	sleep(0.25)


def _scrollTree(vpBounds, notches):
	"""Scrolls the playlist tree viewport using mouse wheel (positive=up, negative=down)."""
	if not vpBounds:
		return
	vpLeft, vpTop, vpRight, vpBottom = vpBounds
	cx = (vpLeft + vpRight) // 2
	cy = (vpTop + vpBottom) // 2
	winUser.setCursorPos(int(cx), int(cy))
	sleep(0.02)
	winUser.mouse_event(winUser.MOUSEEVENTF_WHEEL, 0, 0, int(notches * _WHEEL_DELTA), 0)
	sleep(0.06)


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


def moveSingleRow(tree, srcRow, dstRow, placeAfter=False):
	"""Moves a single row from srcRow to before (or after) dstRow, auto-scrolling if off-screen."""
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
		rows = getPlaylistRows(tree)
		if not rows or curSrc < 0 or curSrc >= len(rows) or curDst < 0 or curDst >= len(rows):
			return False

		vpBounds = getViewportBounds(tree)
		if not vpBounds:
			return False

		srcObj = rows[curSrc]
		if not isRowVisibleInViewport(srcObj, vpBounds):
			try:
				srcObj.scrollIntoView()
				sleep(0.05)
			except Exception:
				pass
			rows = getPlaylistRows(tree)
			if curSrc >= len(rows):
				return False
			srcObj = rows[curSrc]

		if not isRowVisibleInViewport(srcObj, vpBounds):
			return False

		dstObj = rows[curDst]
		if isRowVisibleInViewport(dstObj, vpBounds):
			# When placing below a non-last row, dropping AboveItem on the next row (curDst + 1)
			# is 100% equivalent and uses the most reliable Qt5 drop zone.
			if placeAfter and (curDst + 1) < len(rows) and isRowVisibleInViewport(rows[curDst + 1], vpBounds):
				return _dragVisibleRow(srcObj, rows[curDst + 1], placeAfter=False, vpBounds=vpBounds)
			return _dragVisibleRow(
				srcObj,
				dstObj,
				placeAfter=placeAfter,
				vpBounds=vpBounds,
				isLastRow=(curDst == len(rows) - 1),
			)

		# Destination is off-screen: step-drag to viewport edge, scroll, and continue
		visIndices = [i for i, r in enumerate(rows) if isRowVisibleInViewport(r, vpBounds)]
		if not visIndices:
			return False

		if curDst > visIndices[-1]:
			edgeIdx = visIndices[-1]
			if curSrc != edgeIdx:
				if not _dragVisibleRow(srcObj, rows[edgeIdx], placeAfter=True):
					return False
				curSrc = edgeIdx
			_scrollTree(vpBounds, -4)
		elif curDst < visIndices[0]:
			edgeIdx = visIndices[0]
			if curSrc != edgeIdx:
				if not _dragVisibleRow(srcObj, rows[edgeIdx], placeAfter=False):
					return False
				curSrc = edgeIdx
			_scrollTree(vpBounds, 4)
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

	Returns (movedCount, finalFocusRow).
	"""
	if not tree or not cutRows:
		return (0, targetRow)

	initialRows = _sortVisibleRowsByTop(getPlaylistRows(tree))
	if not initialRows or targetRow < 0 or targetRow >= len(initialRows):
		return (0, targetRow)

	# Snapshot (origIdx, (title, duration)) for every cut item and the anchor item
	uniqueIndices = sorted(set(r for r in cutRows if 0 <= r < len(initialRows) and r != targetRow))
	if not uniqueIndices:
		return (0, targetRow)

	cutSpecs = [(idx, _rowSignature(initialRows[idx])) for idx in uniqueIndices]
	anchorIdx = targetRow
	anchorSig = _rowSignature(initialRows[targetRow])
	movedCount = 0
	finalFocus = targetRow

	for stepNum, (expectedSrc, srcSig) in enumerate(cutSpecs):
		rows = _sortVisibleRowsByTop(getPlaylistRows(tree))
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
			ok = moveSingleRow(tree, srcIdx, dstIdx, placeAfter=placeAfter)
			if not ok:
				break
			# Verify the move took effect in fresh rows; if not yet moved, retry once
			afterRows = _sortVisibleRowsByTop(getPlaylistRows(tree))
			newSrcIdx = _findRowBySignature(afterRows, srcSig, preferIdx=dstIdx)
			newDstIdx = _findRowBySignature(afterRows, anchorSig, preferIdx=dstIdx)
			if newSrcIdx == srcIdx and newDstIdx == dstIdx:
				sleep(0.15)
				ok = moveSingleRow(tree, srcIdx, dstIdx, placeAfter=placeAfter)
				if not ok:
					break

		movedCount += 1

		# Re-locate moved item & anchor after drop to keep exact state for the next item
		afterRows = _sortVisibleRowsByTop(getPlaylistRows(tree))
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

	return (movedCount, finalFocus)
