# VLC Media Player NVDA Add-on

Enhanced accessibility add-on for **VLC Media Player 3.x** with **NVDA**, based on the VLC NVDA Add-on by Javi Dominguez and updated with all improvements developed for the VLC JAWS scripts.

## Requirements

- **VLC Media Player** 3.0 or higher
- **NVDA** 2023.1 or higher

## Features & Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Tab` / `Shift+Tab` | Move through visible playback controls in the main window (passes through natively when Playlist is open) |
| `Enter` | Activate the selected playback control |
| `NVDA+F5` | Restore focus to the playback controls pane |
| `I` | Read playback status (track title, elapsed/total time, `playing`, `recording`, `Muted`, `Loop all` / `Loop one`, etc.; works even when VLC's Status Bar is hidden) |
| `Left` / `Right Arrow` (plain, `Shift`, `Control`, `Alt`, `Control+Alt`) | Seek backward / forward and announce elapsed time |
| `Up` / `Down Arrow`, `Control+Up` / `Down Arrow` | Adjust volume and announce the new volume percentage |
| `M` | Toggle Mute (`Muted` / `Unmuted`) |
| `L` | Cycle Loop mode (`Loop all` / `Loop one` / `No loop`) |
| `R` | Toggle Shuffle / Random mode (`checked` / `unchecked`) |
| `Shift+R` | Toggle Recording (`Recording started` / `Recording stopped`) |
| `[` / `]` / `+` / `-` | Change playback speed and announce the new speed (`Speed: 1.25x`, etc.) |
| `=` | Reset playback speed to normal and announce `Normal speed: 1.00x` |
| `S` | Stop playback (`Stopped` / `Already stopped`) |
| `F` / `F11` | Toggle full screen (`Full Screen is shown` / `Exited full screen`, or `Full screen not available` when no video is playing) |
| `Control+L` | Toggle VLC Playlist view (announces `Playlist` / `Playlist closed` and switches cleanly to native Playlist navigation) |
| `Control+Tab` | Bring layered VLC dialogs/panels or the anchored playlist to the front |
| `Escape` | Exit full screen (`Exited full screen`), or leave a stuck Qt5 menu and return focus |

Additional enhancements:
- Announces the **VLC window title** when switching back into VLC instead of announcing `Mute graphic`.
- Automatic recording state change (`event_stateChange`) and playback speed (`event_nameChange`) announcements.
- Spin button value announcements, Media Information dialog Tab fix, HTML/style tag stripping, and Qt5 editable text cursor/selection tracking.
- Configurable elapsed time & volume verbosity in **NVDA Settings → VLC** (or assign a gesture to Toggle verbosity in Input Gestures).
- **Automatic GitHub Update Checks:** Automatically checks GitHub Releases shortly after NVDA starts and notifies you with release notes and one-click download & install when a newer version is published (configurable in **NVDA Settings → VLC**, including a **Check for updates now** button and an optional Input Gestures command).

## Installation

1. Download and double-click `VLC-*.nvda-addon` from the [Releases](https://github.com/ArslanAnwarCom/VLC-Media-Player-NVDA-AddOn/releases) page to install directly into NVDA.
2. Restart NVDA when prompted.

## License

Covered by the **GNU General Public License**. Based on the original VLC NVDA Add-on by Javi Dominguez.
