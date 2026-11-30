# Snap Store publication (maintainer steps)

ClipVault’s snap uses **strict** confinement with **no** `network` or `network-bind` plugs.

## What this repo already has

| Path | Purpose |
|------|---------|
| `snap/snapcraft.yaml` | Strict snap definition |
| CI `snap` job | Builds the snap and asserts plugs list has no network plugs |

## Exact steps

1. **Create a Snapcraft / Ubuntu One account** at [snapcraft.io](https://snapcraft.io/).

2. **Register the name** (once):

   ```bash
   snapcraft login
   snapcraft register clipvault
   ```

   If `clipvault` is taken, either negotiate a transfer or change `name:` in `snap/snapcraft.yaml` (and this doc) to a free name such as `clipvault-offline`, then re-register.

3. **Build locally** (optional; CI also builds on tags):

   ```bash
   snapcraft pack
   # → clipvault_0.2.0_amd64.snap (arch may vary)
   ```

4. **Upload**:

   ```bash
   snapcraft upload clipvault_*.snap --release=edge
   ```

   Promote to `candidate` / `stable` from the Snapcraft dashboard after smoke-testing on Ubuntu GNOME.

5. **Manual reviews / classic interfaces**  
   This snap does **not** request `classic` confinement or `network`.  
   Some interfaces (`password-manager-service`, `unity7`) may still need a **manual review** the first time. In the [Snapcraft dashboard](https://snapcraft.io/clipvault) → **Listing** / **Releases**, open any “manual review” request and explain:

   - `password-manager-service` — store the AES key in the desktop keyring  
   - `unity7` / `desktop` — StatusNotifier tray on GNOME with AppIndicator  
   - No network plugs by design (offline clipboard manager)

6. **Install for testers**:

   ```bash
   sudo snap install clipvault --edge
   # or from a local file:
   sudo snap install --dangerous ./clipvault_*.snap
   ```

## Plugs (keep offline)

Allowed: `wayland`, `x11`, `desktop`, `desktop-legacy`, `password-manager-service`, `unity7`, `opengl` (from the gnome extension / explicit list).

Forbidden: `network`, `network-bind`, `network-control`, `network-manager`, `network-observe`, `firewall-control`, `raw-usb` (unless a future feature truly needs them — do not add for “convenience”).

## Untested in CI vs real desktop

CI verifies: snap builds; YAML/plugs contain no network plugs.

**Needs a real Ubuntu GNOME session:** tray icon, `wl-paste --watch`, keyring prompts, user daemon autostart, manual keyboard shortcut.
