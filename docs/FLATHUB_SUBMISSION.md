# Flathub submission (owner steps)

ClipVault’s Flatpak uses the GNOME **51** runtime with **no** `--share=network`. Autostart uses the Background portal (not a systemd user service). Portals and the app-id D-Bus own-name are granted by Flatpak automatically — do not list them in finish-args.

## What this repo already has

| Path | Purpose |
|------|---------|
| `packaging/flatpak/io.github.khajanchineeraj.ClipVault.yml` | Manifest used by CI / local builds (`type: dir` source) |
| `flathub/io.github.khajanchineeraj.ClipVault.yml` | Flathub-ready manifest (`type: git` + tag) |
| `flathub/flathub.json` | Preferred architectures / skip icons if needed |
| `data/io.github.khajanchineeraj.ClipVault.metainfo.xml` | AppStream metainfo (screenshots, OARS, branding, developer id) |

## Prerequisites

1. GitHub account that can open PRs against [flathub/flathub](https://github.com/flathub/flathub).
2. Public `https://github.com/khajanchineeraj/clipvault` (Flathub builds from the tagged source).
3. Tag `v0.2.3` (or later) published with a matching commit SHA.
4. Repository must be **public** (or obtain a Flathub `appid-url-not-reachable` exception) so the app-id URL check passes.

## Exact steps

1. **Fork** [flathub/flathub](https://github.com/flathub/flathub) and create a branch, e.g. `io.github.khajanchineeraj.ClipVault`.

2. **Open a submission PR** against `flathub/flathub` that only requests the new app id (Flathub’s current “new app” process — follow [Flathub submission docs](https://docs.flathub.org/docs/for-app-authors/submission)). After approval, Flathub creates `flathub/io.github.khajanchineeraj.ClipVault`.

3. **Push the Flatpak repo contents** to `flathub/io.github.khajanchineeraj.ClipVault`:
   - Copy `flathub/io.github.khajanchineeraj.ClipVault.yml` → repo root as `io.github.khajanchineeraj.ClipVault.yml`
   - Copy `flathub/flathub.json` if present
   - Set `commit:` under the `clipvault` git source to the **exact** `v0.2.3` (or newer) annotated-tag commit SHA from GitHub
   - Do **not** add `--share=network` or any network-related finish-args
   - Do **not** add `--own-name=<app-id>` or `--talk-name=org.freedesktop.portal.*` (automatic; lint errors)

4. **Local check** (on a machine with Flatpak):

   ```bash
   flatpak remote-add --if-not-exists --user flathub https://dl.flathub.org/repo/flathub.flatpakrepo
   flatpak install -y --user org.flatpak.Builder
   flatpak run --command=flatpak-builder-lint org.flatpak.Builder manifest \
     io.github.khajanchineeraj.ClipVault.yml
   flatpak-builder --user --force-clean build-dir io.github.khajanchineeraj.ClipVault.yml
   flatpak-builder --user --export-only --repo=repo build-dir io.github.khajanchineeraj.ClipVault.yml
   flatpak run --command=flatpak-builder-lint org.flatpak.Builder repo repo
   appstreamcli validate data/io.github.khajanchineeraj.ClipVault.metainfo.xml
   ```

5. **Open the app-repo PR** on `flathub/io.github.khajanchineeraj.ClipVault`. Address bot / reviewer comments (AppStream, permissions, screenshot URLs).

6. **After merge**, installs become:

   ```bash
   flatpak install flathub io.github.khajanchineeraj.ClipVault
   flatpak run io.github.khajanchineeraj.ClipVault
   ```

## Permissions to defend in review

Reviewers will ask why each finish-arg exists. Keep the set minimal:

| finish-arg | Why |
|------------|-----|
| `--socket=wayland` / `--socket=fallback-x11` / `--share=ipc` | GTK UI + clipboard |
| `--talk-name=org.freedesktop.secrets` | libsecret / GNOME Keyring |
| `--talk-name=org.kde.StatusNotifierWatcher` (+ AppMenu Registrar) | Tray |

App-id `--own-name` and XDG portal talk-names are **automatic** — omit them. There is **no** `--share=network`.

## Untested on Flathub builders vs real desktop

Verified in this project’s CI (when the Flatpak job is green): manifest finish-args have no network; AppStream lint/validate; bundle build; in-sandbox TCP connect fails.

**Needs a real GNOME Wayland session:** `wl-paste --watch` capture, tray icon appearance, Background portal approval UI, keyring prompts, manual shortcut binding.
