# VLC Media Player NVDA Add-on

Enhanced accessibility add-on for **VLC Media Player 3.x** with **NVDA**, providing improved playback control navigation, status bar reporting, full playlist keyboard reordering, and automatic GitHub updates.

## Requirements

- **VLC Media Player** 3.0 or higher
- **NVDA** 2023.1 or higher

The add-on's own messages and settings are in English.

## Features & Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Tab` / `Shift+Tab` | Move through visible playback controls in the main window (passes through natively when Playlist is open); says `No controls, exit full screen first` when they are hidden in full screen |
| `Enter` | Activate the selected playback control |
| `NVDA+F5` | Restore focus to the playback controls pane |
| `I` | Read playback status (track title, elapsed/total time, `playing`, `recording`, `Muted`, `Loop all` / `Loop one`, etc.; works even when VLC's Status Bar is hidden) |
| `T` then `E` | Enter time mode (low beep, lasts 3 seconds, `Escape` cancels it) and announce **elapsed time** |
| `T` then `R` | Enter time mode (low beep) and announce **remaining time** |
| `T` then `T` | Enter time mode (low beep) and announce **total time** |
| `Left` / `Right Arrow` (plain, `Shift`, `Control`, `Alt`, `Control+Alt`) | Seek backward / forward and announce elapsed time |
| `Up` / `Down Arrow`, `Control+Up` / `Down Arrow` | Adjust volume and announce the new volume percentage |
| `M` | Toggle Mute (`Muted` / `Unmuted`) |
| `L` | Cycle Loop mode (`Loop all` / `Loop one` / `No loop`) |
| `R` | Toggle Shuffle / Random mode (`checked` / `unchecked`) |
| `Shift+R` | Toggle Recording (`Recording started` / `Recording stopped`) |
| `[` / `]` / `+` / `-` | Change playback speed and announce the new speed (`Speed: 1.25x`, etc.) |
| `=` | Reset playback speed to normal and announce `Normal speed: 1.00x` |
| `Control+T` | Open VLC's **Go to Time** dialog with spoken **hours, minutes and seconds** (see [Go to Time Dialog Shortcuts](#go-to-time-dialog-shortcuts)) |
| `S` | Stop playback (`Stopped` / `Already stopped`) |
| `F` / `F11` | Toggle full screen (`Full Screen is shown` / `Exited full screen`, or `Full screen not available` when no video is playing) |
| `Control+L` | Toggle VLC Playlist view (announces `Playlist opened` / `Playlist closed` and focuses the tracks list directly) |
| `Control+Tab` | Bring layered VLC dialogs/panels or the anchored playlist to the front |
| `Escape` | Cancel a pending playlist cut or clear playlist selection, exit full screen (`Exited full screen`), or leave a stuck Qt5 menu and return focus |

### Playlist Multi-Selection & Accessible Reordering Shortcuts

When focused in VLC's Playlist tracks list (docked or undocked), NVDA announces each track's **Title and Duration** (plus `selected` / `cut` state) and provides File-Explorer-style selection and accessible drag-and-drop reordering without changing volume or auto-playing moved tracks:

| Shortcut (in Playlist Tracks) | Action |
| :--- | :--- |
| `Up` / `Down Arrow` | Move through playlist tracks (announces `Title, Duration`) without clearing selection; says `Beginning of playlist` / `End of playlist` at the first / last track instead of changing the volume |
| `Control+Up` / `Control+Down` | Move through playlist tracks without changing volume and without clearing selection (works with both Left and Right `Control`) |
| `Control+Shift+Up` / `Control+Shift+Down` | Move the focused track up or down one place (`Moved above <track>` / `Moved below <track>`, or `Beginning of playlist` / `End of playlist` when it can't go further). Keep `Control+Shift` held to move it several places. If the arrow is held too, NVDA pauses after each move to announce it |
| `Control+Shift+Home` / `Control+Shift+End` | Move the focused track to the beginning or end of the playlist (`Moved to the beginning` / `Moved to the end`); this takes longer in long playlists |
| `Control+Space` | Select or unselect the focused track (`Selected <title>, N items selected` / `Unselected <title>`) without pausing playback |
| `Shift+Up` / `Shift+Down` | Extend selection to the previous or next track |
| `Control+A` | Select all tracks in the playlist |
| `Control+X` or `Control+Shift+X` | Cut selected track(s) (or the focused track if none selected) for moving (`Cut ... ready to move`) |
| `Control+Shift+V` (or `Control+V` when tracks are cut) | Move cut track(s) **above** the focused track (`Moved ... above <target>`, or `Move not completed` if VLC did not move every track); plain `Control+V` still opens VLC's Open URL dialog whenever no tracks are cut |
| `Control+Alt+V` | Move cut track(s) **below** the focused track (`Moved ... below <target>`) |
| `Escape` | Cancel pending cut (`Cut cancelled`) or clear playlist selection (`Selection cleared`) |

### Go to Time Dialog Shortcuts

In the time field of VLC's Go to Time dialog (`Control+T`):

| Shortcut (in the Time Field) | Action |
| :--- | :--- |
| `0` to `9` (also on the number pad) | Type the hours, minutes or seconds; the next part is selected automatically when the current one is complete |
| `Tab` / `Shift+Tab` | Move to the next / previous part, or leave the time field |
| `Left` / `Right Arrow` (plain or `Control`) | Move to the previous / next part |
| `Home` / `End` | Move to the hours / seconds |
| `Up` / `Down Arrow` | Change the current part by 1 |
| `PageUp` / `PageDown` | Change the current part by 10 |
| `Backspace` or `Delete` | Set the current part to 0 |
| `Space` | Announce the whole time |
| `Enter` | Go to the time |

### Commands Without a Default Shortcut

You can assign these in **NVDA Menu → Preferences → Input gestures**, under **VLC Pro**:

- **Toggle verbosity:** Turn elapsed time and volume announcements on or off.
- **Check for VLC Media Player add-on updates:** Look for a new version straight away.

### Additional Enhancements

- Announces the **VLC window title** when switching back into VLC instead of announcing `Mute graphic`.
- Automatic recording state change (`event_stateChange`) and playback speed (`event_nameChange`) announcements.
- Spin button value announcements, Media Information dialog Tab fix, HTML/style tag stripping, and Qt5 editable text cursor/selection tracking.
- Configurable elapsed time & volume verbosity in **NVDA Settings → VLC Pro** (or assign a gesture to Toggle verbosity in Input Gestures).
- **Automatic GitHub Update Checks:** Automatically checks GitHub Releases shortly after NVDA starts and notifies you with release notes and one-click download & install when a newer version is published (configurable in **NVDA Settings → VLC Pro**, including a **Check for updates now** button and an optional Input Gestures command).

## Installation

1. Download and double-click `VLC-Media-Player-*.nvda-addon` from the [Releases](https://github.com/ArslanAnwarCom/VLC-Media-Player-NVDA-AddOn/releases) page to install directly into NVDA.
2. *(Upgrading from v1.1.0 or earlier)* If you previously installed an older version under the internal ID `VLC`, remove the old `VLC` entry in **NVDA Tools → Add-on Store → Installed Add-ons** (or restart NVDA once after installing `VLC-Media-Player` so it cleans up automatically).
3. Restart NVDA when prompted.

## Related Project

- **Using JAWS instead of NVDA?** Check out the companion [VLC Media Player JAWS Scripts](https://github.com/ArslanAnwarCom/VLC-Media-Player-JAWS-Scripts) with matching features and keyboard shortcuts.

## License

Covered by the **GNU General Public License**.
