# -*- coding: UTF-8 -*-

# Hours / minutes / seconds model for VLC's "Go to Time" dialog (Ctrl+T).
# This file is covered by the GNU General Public License.
# See the file COPYING.txt for more details.

# VLC 3's time field gives screen readers neither a name nor a value, and moving between
# its hours, minutes and seconds fires no focus event. So the add-on keeps the time itself,
# speaks it, and types it into VLC's field after every change.

HOURS = 0
MINUTES = 1
SECONDS = 2
MAXIMUMS = (23, 59, 59)


class TimeEntry(object):

	def __init__(self, hwnd, totalSeconds=0):
		#: Window handle of the dialog this entry belongs to.
		self.hwnd = hwnd
		self.part = HOURS
		self._firstDigit = None
		self.setSeconds(totalSeconds)

	def setSeconds(self, totalSeconds):
		totalSeconds = min(max(0, int(totalSeconds or 0)), 24 * 3600 - 1)
		self.values = [totalSeconds // 3600, totalSeconds // 60 % 60, totalSeconds % 60]
		self._firstDigit = None

	@property
	def value(self):
		return self.values[self.part]

	@property
	def maximum(self):
		return MAXIMUMS[self.part]

	@property
	def digits(self):
		"""The six digits to type into VLC's field."""
		return "%02d%02d%02d" % tuple(self.values)

	@property
	def timeString(self):
		return "%d:%02d:%02d" % tuple(self.values) if self.values[HOURS] else "%d:%02d" % tuple(self.values[1:])

	def movePart(self, step):
		"""Moves to another part. Returns False, without moving, when there is none in that direction."""
		return self.setPart(self.part + step)

	def setPart(self, part):
		self._firstDigit = None
		if not HOURS <= part <= SECONDS:
			return False
		self.part = part
		return True

	def typeDigit(self, digit):
		"""Types a digit in the current part. Returns None if it does not fit,
		True if the part is now complete, or False if it can take another digit."""
		if self._firstDigit is None:
			self.values[self.part] = digit
			if digit * 10 > self.maximum:
				return True
			self._firstDigit = digit
			return False
		value = self._firstDigit * 10 + digit
		if value > self.maximum:
			return None
		self.values[self.part] = value
		self._firstDigit = None
		return True

	def clearPart(self):
		self._firstDigit = None
		self.values[self.part] = 0

	def changeValue(self, step):
		self._firstDigit = None
		self.values[self.part] = min(max(0, self.value + step), self.maximum)
