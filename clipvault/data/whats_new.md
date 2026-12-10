# What's new in ClipVault 0.3.10

### Security

- Image previews now decode only PNG, JPEG, GIF, WebP and SVG, recognised by their first bytes; other data gets no preview. A 5-byte JPEG XL header copied as an image could make the system's JPEG XL decoder run forever (found by the new GitHub fuzz job, CV-13)

### Fixed

- Turning on GNOME's "Use Extensions" switch while ClipVault is running now enables the ClipVault extension straight away, without restarting ClipVault; the "extensions are turned off" banner goes away, and the "log out and back in" banner clears once GNOME Shell has loaded the extension. The banner now says the ClipVault switch alone has no effect while "Use Extensions" is off, and no longer asks you to log out (CV-9, CV-10)
- The "extensions are turned off" banner now points to the Extensions app and its "Use Extensions" switch (or a `gsettings` command when the app is not installed); it is shown once more even if the old banner was dismissed; it named a Settings → Extensions page that Ubuntu's GNOME Settings does not have
- Settings: a setting change whose save failed is no longer copied into the backup copy (`config.json.last-good`) by a later reload; the copy holds only saved settings
- Lock screen: Backspace, Delete and Enter now reach the PIN field; the history shortcuts no longer catch them while ClipVault is locked, so Enter unlocks (CV-15)
- Lock screen: wrong PINs now lock the entry for 30 seconds, then 2 minutes, then 5 minutes for each later lockout, instead of a fixed 5 minutes; a correct PIN resets this. While locked out, the PIN field and Unlock button are disabled and the time left counts down live. The lockout is still kept in memory only (CV-15)
- Lock screen: a damaged or unreadable lock settings file (`lock.json`) now keeps ClipVault locked instead of turning the lock off. The lock screen says "Lock settings are damaged. Turn the lock off in Preferences and set a new PIN." `lock.json` is now written in one step, so a failed save (for example a full disk) leaves the previous file intact (CV-15)
- Backspace in the history search box edits the search again; it removed the selected clip (CV-15)
- The systemd user service (`clipvault.service`) starts again on systemd 259 (Ubuntu 26.04). It stopped with "Failed to drop capabilities" and restarted forever; one hardening setting is replaced by its parts that a user service may apply, and the service now gives up after 5 failed starts in 2 minutes (CV-16)
- The lock settings file (`lock.json`) now follows `XDG_CONFIG_HOME` (when the new location has no readable `lock.json`, the one in `~/.config/clipvault` is carried over, so an enabled lock stays on), and the test and mutation-testing runs use a throwaway home folder, so they can no longer write a test `lock.json` into your real settings (CV-15)
- UI action inventory check: PyYAML (`python3-yaml`) is now required, with a clear error when it is missing, instead of a fallback parser that could read a malformed value differently; a click test whose only "activation" is text inside a string is rejected (now tested for unittest ids too)

### Changed

- Releases are built and published by GitHub Actions. The `.deb` and `SHA256SUMS` carry GitHub build provenance attestations; verify them with `gh attestation verify` (see the README)
