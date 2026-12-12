# What's new in ClipVault 0.4.0

### Removed

- The app lock (PIN / PAM) is gone: no lock screen, no lock, PIN or auto-lock settings in Preferences, and the tray always lists the recent clips. A `lock.json` left from earlier use kept ClipVault locked after an upgrade with no way in except deleting the file by hand. The daemon now tries to delete a leftover `lock.json` when it starts, so going back to an older version afterwards starts with its lock off. If the file cannot be deleted, the daemon logs a warning and leaves it; an older version would then start locked again until the file is removed by hand. Anyone at your unlocked desktop can open the history and change Preferences, so lock your screen when you step away; history stays encrypted on disk. The `python3-argon2` dependency, used only for the PIN, is dropped (CV-27)

### Fixed

- With auto-clear on, pasting a text item you marked sensitive (or a memory-only text item) from the popup or the tray now starts the auto-clear timer even when ClipVault finds no secret in its text. Images are not auto-cleared. Before, only items with a detected secret were cleared (CV-27)
