/* ClipVault GNOME Shell extension — clipboard capture for Mutter/Wayland.
 *
 * Mutter does not implement wlr-data-control or ext-data-control, so
 * ``wl-paste --watch`` cannot observe the clipboard. This extension
 * listens to Meta.Selection owner-changed inside the Shell and forwards
 * content to the ClipVault daemon via org.gtk.Actions.
 */

import Meta from 'gi://Meta';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const DAEMON_BUS_NAME = 'io.github.khajanchineeraj.ClipVault';
const DAEMON_OBJECT_PATH = '/io/github/khajanchineeraj/ClipVault';
const ACTIONS_IFACE = 'org.gtk.Actions';

const OWN_BUS_NAME = 'org.gnome.Shell.Extensions.clipvault';
const OWN_OBJECT_PATH = '/org/gnome/Shell/Extensions/clipvault';

const CLIPBOARD_TYPE = St.ClipboardType.CLIPBOARD;
const DEBOUNCE_MS = 150;
const MAX_TEXT_CHARS = 10 * 1024 * 1024;

const TEXT_MIME_TYPES = [
    'text/plain;charset=utf-8',
    'UTF8_STRING',
    'text/plain',
    'STRING',
];

const IMAGE_MIME_TYPES = [
    'image/png',
    'image/jpeg',
    'image/jpg',
    'image/gif',
    'image/webp',
    'image/svg+xml',
];

// KeePassXC / KDE / Chromium password-manager clipboard hints
const PASSWORD_HINT_MIMES = [
    'x-kde-passwordManagerHint',
    'application/x-kde-passwordManagerHint',
    'x-kde-password',
    'chromium/x-password',
    'x-unity-password',
];

const DBUS_IFACE = `
<node>
  <interface name="org.gnome.Shell.Extensions.clipvault">
    <method name="InjectClipboardText">
      <arg type="s" direction="in" name="text"/>
    </method>
    <method name="InjectClipboardSecret">
      <arg type="s" direction="in" name="text"/>
    </method>
    <method name="InjectClipboardImagePng">
      <arg type="s" direction="in" name="pngBase64"/>
    </method>
    <method name="GetStatus">
      <arg type="b" direction="out" name="active"/>
    </method>
  </interface>
</node>`;

export default class ClipVaultExtension extends Extension {
    enable() {
        this._paused = false;
        this._debounceId = 0;
        this._clipboard = St.Clipboard.get_default();
        this._selection = global.display.get_selection();
        this._ownerChangedId = this._selection.connect(
            'owner-changed',
            this._onOwnerChanged.bind(this)
        );
        this._dbus = Gio.DBusExportedObject.wrapJSObject(DBUS_IFACE, this);
        this._dbus.export(Gio.DBus.session, OWN_OBJECT_PATH);
        this._ownName = Gio.DBus.session.own_name(
            OWN_BUS_NAME,
            Gio.BusNameOwnerFlags.NONE,
            null,
            null
        );
        console.debug('clipvault: clipboard capture enabled');
    }

    disable() {
        if (this._debounceId) {
            GLib.source_remove(this._debounceId);
            this._debounceId = 0;
        }
        if (this._ownerChangedId && this._selection) {
            this._selection.disconnect(this._ownerChangedId);
            this._ownerChangedId = 0;
        }
        if (this._dbus) {
            this._dbus.unexport();
            this._dbus = null;
        }
        if (this._ownName) {
            Gio.DBus.session.unown_name(this._ownName);
            this._ownName = 0;
        }
        this._selection = null;
        this._clipboard = null;
        console.debug('clipvault: clipboard capture disabled');
    }

    // D-Bus: headless CI has no seat keyboard so external wl-copy/GTK clients
    // cannot take the Wayland clipboard. Injecting via St.Clipboard exercises
    // the same Meta.Selection → forward path used for real app copies.
    InjectClipboardText(text) {
        this._injectText(text, false);
    }

    InjectClipboardSecret(text) {
        // Force password-manager path (capture-text-secret) for smoke tests.
        this._injectText(text, true);
    }

    InjectClipboardImagePng(pngBase64) {
        if (!this._clipboard)
            return;
        let bytes;
        try {
            bytes = GLib.base64_decode(pngBase64);
        } catch (e) {
            console.debug(`clipvault: bad image payload: ${e.message}`);
            return;
        }
        if (!bytes || bytes.length === 0)
            return;
        const gbytes = GLib.Bytes.new(bytes);
        // Mirror GNOME Screenshot: image/png plus a non-empty text offer
        // (file URI / path). Image must win over get_text.
        this._clipboard.set_text(CLIPBOARD_TYPE, 'file:///tmp/clipvault-screenshot-smoke.png');
        this._clipboard.set_content(CLIPBOARD_TYPE, 'image/png', gbytes);
        if (this._debounceId) {
            GLib.source_remove(this._debounceId);
            this._debounceId = 0;
        }
        this._debounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, DEBOUNCE_MS, () => {
            this._debounceId = 0;
            // Prefer the same image-first path as a real screenshot copy.
            this._readAndForward();
            return GLib.SOURCE_REMOVE;
        });
    }

    _injectText(text, forceSecret) {
        if (!this._clipboard)
            return;
        this._clipboard.set_text(CLIPBOARD_TYPE, text);
        // Headless Mutter often omits owner-changed for St.Clipboard writes;
        // force the same read/forward path real copies use after debounce.
        if (this._debounceId) {
            GLib.source_remove(this._debounceId);
            this._debounceId = 0;
        }
        this._debounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, DEBOUNCE_MS, () => {
            this._debounceId = 0;
            if (forceSecret)
                this._forwardText(text, true);
            else
                this._readAndForward();
            return GLib.SOURCE_REMOVE;
        });
    }

    GetStatus() {
        return !!this._clipboard;
    }

    _onOwnerChanged(_selection, selectionType, _source) {
        if (selectionType !== Meta.SelectionType.SELECTION_CLIPBOARD)
            return;
        if (this._paused)
            return;

        if (this._debounceId) {
            GLib.source_remove(this._debounceId);
            this._debounceId = 0;
        }
        // Debounce: Electron/GTK often update the clipboard several times per Ctrl+C.
        this._debounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, DEBOUNCE_MS, () => {
            this._debounceId = 0;
            this._readAndForward();
            return GLib.SOURCE_REMOVE;
        });
    }

    _readAndForward() {
        if (this._paused || !this._clipboard)
            return;

        // Detect password-manager MIME hints first.
        this._detectPasswordHint(0, (hasHint) => {
            if (this._paused)
                return;
            // GNOME Screenshot (and many apps) offer image/png alongside a
            // text URI/path. Prefer image MIME — same rule as the X11 monitor —
            // so PNG is not dropped when get_text returns a non-empty string.
            if (!hasHint) {
                this._tryMimeTypes(IMAGE_MIME_TYPES, 0, false, (gotImage) => {
                    if (gotImage || this._paused)
                        return;
                    this._readTextOrMime(hasHint);
                });
                return;
            }
            this._readTextOrMime(hasHint);
        });
    }

    _readTextOrMime(hasHint) {
        this._clipboard.get_text(CLIPBOARD_TYPE, (_clip, text) => {
            if (this._paused)
                return;
            if (text) {
                let value = text;
                if (value.endsWith('\0'))
                    value = value.slice(0, -1);
                if (value) {
                    if (value.length > MAX_TEXT_CHARS)
                        value = value.slice(0, MAX_TEXT_CHARS);
                    this._forwardText(value, hasHint);
                    return;
                }
            }
            // Fall through to typed MIME reads (odd text labels).
            this._tryMimeTypes(TEXT_MIME_TYPES, 0, hasHint, null);
        });
    }

    _detectPasswordHint(index, callback) {
        if (index >= PASSWORD_HINT_MIMES.length) {
            callback(false);
            return;
        }
        const mime = PASSWORD_HINT_MIMES[index];
        this._clipboard.get_content(CLIPBOARD_TYPE, mime, (_clip, bytes) => {
            if (bytes !== null && bytes.get_size() > 0) {
                callback(true);
                return;
            }
            this._detectPasswordHint(index + 1, callback);
        });
    }

    _forwardText(value, hasHint) {
        const action = hasHint ? 'capture-text-secret' : 'capture-text';
        this._activateAction(action, value);
    }

    _tryMimeTypes(types, index, hasHint = false, done = null) {
        if (index >= types.length || this._paused) {
            if (done)
                done(false);
            return;
        }

        const mime = types[index];
        this._clipboard.get_content(CLIPBOARD_TYPE, mime, (_clip, bytes) => {
            if (this._paused) {
                if (done)
                    done(false);
                return;
            }
            if (bytes === null || bytes.get_size() === 0) {
                this._tryMimeTypes(types, index + 1, hasHint, done);
                return;
            }

            const data = bytes.get_data();
            if (!data || data.length === 0) {
                this._tryMimeTypes(types, index + 1, hasHint, done);
                return;
            }

            if (IMAGE_MIME_TYPES.includes(mime)) {
                const b64 = GLib.base64_encode(data);
                this._activateAction('capture-image', b64);
                if (done)
                    done(true);
                return;
            }

            let text;
            try {
                text = new TextDecoder('utf-8', {fatal: false}).decode(data);
            } catch (e) {
                this._tryMimeTypes(types, index + 1, hasHint, done);
                return;
            }
            if (text.endsWith('\0'))
                text = text.slice(0, -1);
            if (!text) {
                this._tryMimeTypes(types, index + 1, hasHint, done);
                return;
            }
            if (text.length > MAX_TEXT_CHARS)
                text = text.slice(0, MAX_TEXT_CHARS);
            this._forwardText(text, hasHint);
            if (done)
                done(true);
        });
    }

    _activateAction(name, value) {
        // org.gtk.Actions.Activate(s name, av parameter, a{sv} platform_data)
        const params = new GLib.Variant('(sava{sv})', [
            name,
            [new GLib.Variant('s', value)],
            {},
        ]);
        Gio.DBus.session.call(
            DAEMON_BUS_NAME,
            DAEMON_OBJECT_PATH,
            ACTIONS_IFACE,
            'Activate',
            params,
            null,
            Gio.DBusCallFlags.NO_AUTO_START,
            -1,
            null,
            (connection, result) => {
                try {
                    connection.call_finish(result);
                } catch (e) {
                    console.debug(`clipvault: ${name} not delivered: ${e.message}`);
                }
            }
        );
    }
}
