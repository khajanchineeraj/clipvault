"""Background daemon for clipboard monitoring."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
import contextlib
import logging
import signal
import sys
from pathlib import Path

from gi.repository import Gio, GLib

from .autoclear import AutoClearManager
from .compositor import choose_monitor_backend, is_wayland
from .config import Config
from .crypto import CryptoManager, get_keyring_manager
from .gnome_monitor import GnomeShellClipboardMonitor
from .gui import ClipVaultApp
from .incognito import IncognitoTimer
from .lock import LockManager
from .memory_store import MemorySensitiveStore
from .monitor import ClipboardMonitor
from .panic import PanicWipe
from .paths import EXIT_ALREADY_RUNNING, claim_pid_file, pid_file_path, remove_pid_file
from .sandbox import detect_sandbox, probe_wl_paste, request_background_portal
from .secrets import SecretDetector
from .storage import ClipboardStorage
from .tray import TrayIndicator
from .wayland_monitor import WaylandClipboardMonitor

logger = logging.getLogger(__name__)


class ClipVaultDaemon:
    """Background daemon that monitors clipboard and manages GUI."""

    def __init__(self):
        self.sandbox = detect_sandbox()
        logger.info(
            "Sandbox=%s; network enforced by %s; %s",
            self.sandbox.kind,
            self.sandbox.network_enforced_by,
            self.sandbox.clipboard_watch_notes,
        )
        self.config = Config()
        self.crypto = CryptoManager()
        self.keyring = get_keyring_manager()

        key = self.keyring.retrieve_key()
        if key is None:
            logger.info("Generating new encryption key")
            key = self.crypto.generate_key()
            if not self.keyring.store_key(key):
                # Headless / broken Secret Service: fall back to file keyring
                from .crypto import FallbackKeyringManager

                logger.warning("GNOME Keyring store failed; falling back to file key storage")
                self.keyring = FallbackKeyringManager()
                if not self.keyring.store_key(key):
                    raise RuntimeError("Could not initialize secure key storage")
        self.crypto.set_key(key)

        self.storage = ClipboardStorage(
            crypto_manager=self.crypto,
            max_history=self.config.max_history,
            auto_expire_days=self.config.auto_expire_days,
        )
        self.secret_detector = SecretDetector()
        self.lock_mgr = LockManager()
        self.memory_store = MemorySensitiveStore()
        # Incognito never sticks across logout: clear any persisted flag on start.
        if self.config.incognito_mode:
            self.config.set("incognito_mode", False)
        self.incognito = IncognitoTimer(on_expire=self._on_incognito_expired)

        # Clipboard monitor — GNOME Mutter has no data-control; use Shell extension.
        backend = choose_monitor_backend()
        if self.sandbox.is_sandboxed and backend == "wl-clipboard" and not probe_wl_paste():
            logger.warning(
                "Wayland sandbox without wl-paste; using GTK monitor "
                "(background capture limited until focused). %s",
                self.sandbox.clipboard_watch_notes,
            )
            backend = "gtk"
        if backend == "gnome-shell":
            logger.info(
                "GNOME Wayland detected: using Shell extension capture "
                "(Mutter lacks wlr/ext-data-control; wl-paste --watch will not work)"
            )
            self.monitor = GnomeShellClipboardMonitor(
                on_text=self._on_text_captured,
                on_image=self._on_image_captured,
            )
            self.monitor_type = "gnome-shell"
            self._extension_status = {
                "needs_relogin": False,
                "blocked": False,
                "message": None,
            }
            try:
                from . import extension as ext_mod

                GLib.idle_add(self._auto_enable_extension)
                # CV-10: enable again when the user turns "Use Extensions" on,
                # and drop the re-login hint once Shell has loaded the extension.
                self._ext_settings_watch = ext_mod.watch_user_extensions(
                    self._on_user_extensions_changed
                )
                self._ext_loaded_watch = ext_mod.watch_extension_loaded(self._on_extension_loaded)
            except Exception as e:
                logger.warning("Could not auto-enable Shell extension: %s", e)
        elif backend == "wl-clipboard":
            logger.info("Using wl-clipboard monitor (data-control compositor)")
            try:
                self.monitor = WaylandClipboardMonitor(
                    on_text=self._on_text_captured,
                    on_image=self._on_image_captured,
                )
                self.monitor_type = "wayland"
            except RuntimeError as e:
                logger.warning(f"Wayland monitor unavailable: {e}")
                self.monitor = ClipboardMonitor(
                    on_text=self._on_text_captured,
                    on_image=self._on_image_captured,
                )
                self.monitor_type = "gtk-fallback"
        else:
            logger.info("Using GTK clipboard monitor")
            self.monitor = ClipboardMonitor(
                on_text=self._on_text_captured,
                on_image=self._on_image_captured,
            )
            self.monitor_type = "gtk" if is_wayland() else "x11"

        if hasattr(self.monitor, "skip_password_managers"):
            self.monitor.skip_password_managers = self.config.skip_password_managers
        # Auto-clear
        self.auto_clear = AutoClearManager(
            timeout_seconds=self.config.auto_clear_seconds,
            get_clipboard_hash=self._get_live_clipboard_hash,
            clear_clipboard=self._clear_live_clipboard,
            on_countdown=self._on_clear_countdown,
        )

        # GUI
        self.app = ClipVaultApp(
            storage=self.storage,
            monitor=self.monitor,
            secret_detector=self.secret_detector,
            lock_mgr=self.lock_mgr,
            memory_store=self.memory_store,
            config=self.config,
            auto_clear=self.auto_clear,
            daemon=self,
        )

        # Tray object only — helper process starts after we own the PID lock.
        self.tray = None
        if self.config.enable_tray_icon:
            try:
                self.tray = TrayIndicator(
                    self.app,
                    on_toggle_pause=self._on_tray_pause,
                    on_show_window=lambda: self.app.activate_action("toggle", None),
                    on_clear_history=lambda: self.app.activate_action("clear-history", None),
                    on_show_preferences=lambda: self.app.activate_action("preferences", None),
                    on_quit=lambda: self.app.activate_action("quit", None),
                    on_panic=lambda: self.app.activate_action("panic", None),
                    lock_mgr=self.lock_mgr,
                )
            except Exception as e:
                logger.warning(f"Tray unavailable: {e}")

        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGINT, self._handle_signal)

        if not hasattr(self, "_extension_status"):
            self._extension_status = {
                "needs_relogin": False,
                "blocked": False,
                "message": None,
            }
        self.pid_file = pid_file_path()
        self._stopped = False
        self._holding_app = False
        self._pid_claimed = False

        # Screen lock / suspend listeners (best-effort)
        GLib.idle_add(self._setup_session_signals)
        # Incognito timer tick (1s)
        GLib.timeout_add_seconds(1, self._incognito_tick)

        # Flatpak: request Background portal for autostart (best-effort; needs session)
        if self.sandbox.prefers_background_portal:
            from . import APP_ID

            GLib.idle_add(lambda: request_background_portal(APP_ID) or False)

        logger.info("ClipVault daemon initialized")

    # ---- capture ----

    def _on_text_captured(self, text: str, password_manager_hint: bool = False):
        # Defense in depth: never persist PNG/binary clipboard payloads as text
        if text and (
            text.startswith("\x89PNG") or "\x00" in text[:64] or text.startswith("PNG\r\n")
        ):
            logger.debug("Ignoring binary-looking text capture (%d chars)", len(text))
            return
        if password_manager_hint and self.config.skip_password_managers:
            logger.info("Skipping password manager content (user preference)")
            return
        try:
            is_sensitive, reason = self.secret_detector.is_sensitive(
                text, password_manager_hint=password_manager_hint
            )
            content_hash = AutoClearManager.hash_text(text)

            if is_sensitive and self.config.memory_only_sensitive:
                if not self.memory_store.has_hash(content_hash):
                    self.memory_store.add_text(
                        text, content_hash, password_manager_hint=password_manager_hint
                    )
                    logger.info("Sensitive text kept in memory only (%s)", reason)
                self.auto_clear.schedule(content_hash)
                self._notify_history_changed()
                return

            added = self.storage.add_text(text, marked_sensitive=is_sensitive)
            if added:
                logger.info("Captured text entry (sensitive=%s reason=%s)", is_sensitive, reason)
                self._notify_history_changed()
            if is_sensitive:
                self.auto_clear.schedule(content_hash)
        except Exception as e:
            logger.error(f"Failed to store text: {e}")

    def _on_image_captured(self, data: bytes, format: str):
        try:
            AutoClearManager.hash_content(data)
            # Images are not auto-flagged sensitive unless memory-only forced somehow
            added = self.storage.add_image(data, format)
            if added:
                logger.info(f"Captured image: {len(data)} bytes, format={format}")
                self._notify_history_changed()
        except Exception as e:
            logger.error(f"Failed to store image: {e}")

    def _notify_history_changed(self):
        """Refresh the popup list when a new item is stored."""
        if self.app and getattr(self.app, "window", None):
            GLib.idle_add(self.app.window.refresh_history)
        if self.app and hasattr(self.app, "refresh_tray_recent"):
            GLib.idle_add(self.app.refresh_tray_recent)

    def schedule_auto_clear_for_text(self, text: str):
        """Called when pasting a sensitive item back to clipboard."""
        if self.config.auto_clear_seconds <= 0:
            return
        is_sensitive, _ = self.secret_detector.is_sensitive(text)
        # Also check if marked sensitive via memory store / storage flags handled by caller
        if is_sensitive:
            self.auto_clear.schedule(AutoClearManager.hash_text(text))

    def _get_live_clipboard_hash(self):
        """Best-effort current clipboard content hash."""
        try:
            if is_wayland():
                import subprocess

                r = subprocess.run(
                    ["wl-paste", "--no-newline"],
                    capture_output=True,
                    timeout=2,
                )
                if r.returncode == 0 and r.stdout:
                    return AutoClearManager.hash_content(r.stdout)
            # GTK path is async; return None if we can't sync-read
            return None
        except Exception:
            return None

    def _clear_live_clipboard(self):
        try:
            if is_wayland():
                import subprocess

                subprocess.run(["wl-copy", "--clear"], check=False, timeout=2)
            elif hasattr(self.monitor, "set_clipboard_text"):
                self.monitor.set_clipboard_text("")
        except Exception as e:
            logger.error(f"Clear clipboard failed: {e}")

    def _on_clear_countdown(self, remaining: int):
        # Forward to GUI if window exists
        if self.app and self.app.window:
            GLib.idle_add(self.app.window.update_clear_countdown, remaining)

    # ---- tray / pause / incognito ----

    def _on_tray_pause(self, paused: bool):
        if paused:
            self.enable_incognito(self.config.incognito_duration_minutes)
        else:
            self.disable_incognito()

    def enable_incognito(self, duration_minutes: int | None = None) -> None:
        """Enable incognito for *duration_minutes* (None = until off)."""
        mins = duration_minutes
        if mins is None:
            mins = self.config.incognito_duration_minutes
        self.incognito.enable(mins)
        self.config.set("incognito_mode", True)
        # Remember last chosen duration for next enable (None = until off)
        self.config.set("incognito_duration_minutes", mins)
        self.monitor.set_paused(True)
        self._sync_incognito_ui()

    def disable_incognito(self) -> None:
        self.incognito.disable()
        self.config.set("incognito_mode", False)
        self.monitor.set_paused(False)
        self._sync_incognito_ui()

    def _on_incognito_expired(self) -> None:
        logger.info("Incognito timer expired — resuming capture")
        self.config.set("incognito_mode", False)
        self.monitor.set_paused(False)
        self._sync_incognito_ui()

    def _incognito_tick(self) -> bool:
        if self.incognito.tick():
            # expire callback already synced
            pass
        elif self.incognito.enabled:
            self._sync_incognito_ui(label_only=True)
        return True  # keep GLib timeout

    def _sync_incognito_ui(self, label_only: bool = False) -> None:
        def _apply():
            status = self.incognito.status_dict()
            if self.app and hasattr(self.app, "set_incognito_info_state"):
                if status.get("enabled"):
                    label = status.get("label") or "on"
                    self.app.set_incognito_info_state(
                        f"Incognito · {label}" if label else "Incognito"
                    )
                else:
                    self.app.set_incognito_info_state("")
            if self.app and self.app.window and hasattr(self.app.window, "update_incognito_ui"):
                self.app.window.update_incognito_ui(status)
            return False

        GLib.idle_add(_apply)

    def incognito_status(self) -> dict:
        return self.incognito.status_dict()

    # ---- session lock / suspend ----

    def _setup_session_signals(self):
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            # GNOME ScreenSaver
            self._bus.signal_subscribe(
                None,
                "org.gnome.ScreenSaver",
                "ActiveChanged",
                None,
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_screensaver_signal,
                None,
            )
            # logind PrepareForSleep
            system_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            system_bus.signal_subscribe(
                "org.freedesktop.login1",
                "org.freedesktop.login1.Manager",
                "PrepareForSleep",
                "/org/freedesktop/login1",
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_prepare_for_sleep,
                None,
            )
            logger.info("Session lock/suspend signals subscribed")
        except Exception as e:
            logger.warning(f"Could not subscribe to session signals: {e}")
        return False

    def _on_screensaver_signal(self, connection, sender, path, iface, signal, params, *args):
        try:
            active = bool(params.unpack()[0])
            if active and self.lock_mgr.lock_enabled:
                self.lock_mgr.lock()
                logger.info("Locked due to screen lock")
        except Exception as e:
            logger.debug(f"screensaver signal error: {e}")

    def _on_prepare_for_sleep(self, connection, sender, path, iface, signal, params, *args):
        try:
            sleeping = bool(params.unpack()[0])
            if sleeping and self.lock_mgr.lock_enabled:
                self.lock_mgr.lock()
                logger.info("Locked due to suspend")
        except Exception as e:
            logger.debug(f"suspend signal error: {e}")

    # ---- panic ----

    def panic_wipe(self) -> dict:
        wipe = PanicWipe(
            crypto_manager=self.crypto,
            keyring_manager=self.keyring,
            memory_store=self.memory_store,
            clear_clipboard=self._clear_live_clipboard,
        )
        results = wipe.wipe()
        # Re-init empty storage with new key
        self.storage = ClipboardStorage(
            crypto_manager=self.crypto,
            max_history=self.config.max_history,
            auto_expire_days=self.config.auto_expire_days,
        )
        if self.app:
            self.app.storage = self.storage
            if self.app.window:
                self.app.window.storage = self.storage
                GLib.idle_add(self.app.window.refresh_history)
        return results

    # ---- lifecycle ----

    def _auto_enable_extension(self):
        """Add the extension to enabled-extensions and refresh the banner (idle callback)."""
        from . import extension as ext_mod

        status = ext_mod.ensure_enabled(allow_user_copy=False)
        self._extension_status = status
        if status.get("blocked"):
            logger.warning("%s", status.get("message") or status.get("detail"))
        elif status.get("needs_relogin"):
            logger.info("%s", status.get("message"))
        else:
            logger.info(
                "Shell extension: enabled=%s active=%s",
                status.get("enabled"),
                status.get("active"),
            )
        self._refresh_extension_banner()
        return False

    def _refresh_extension_banner(self):
        win = getattr(self.app, "window", None) if getattr(self, "app", None) else None
        if win is not None and hasattr(win, "_update_extension_banner"):
            win._update_extension_banner()

    def _on_user_extensions_changed(self):
        """org.gnome.shell disable-user-extensions changed: re-check and re-enable."""
        logger.info("GNOME user extensions setting changed; re-checking Shell extension")
        GLib.idle_add(self._auto_enable_extension)

    def _on_extension_loaded(self):
        """Shell loaded the extension: a pending re-login hint no longer applies."""
        status = getattr(self, "_extension_status", None) or {}
        if not status.get("needs_relogin"):
            return
        self._extension_status = {
            **status,
            "active": True,
            "needs_relogin": False,
            "message": None,
            "detail": "active",
        }
        logger.info("Shell extension loaded; clipboard capture is active")
        self._refresh_extension_banner()

    def extension_ui_hint(self) -> dict:
        """Status for the one-time re-login / extensions-disabled banner."""
        return getattr(
            self,
            "_extension_status",
            {"needs_relogin": False, "blocked": False, "message": None},
        )

    def _ensure_login_autostart(self):
        """Enable the user unit when Start-at-login is preferred (default True)."""
        prefer = True
        if self.config is not None:
            prefer = bool(self.config.get("start_at_login", True))
        from . import autostart as autostart_mod

        with contextlib.suppress(OSError):
            if autostart_mod.upgrade_user_autostart():
                logger.info("Updated the login autostart entry to `launch --autostart`")
        if prefer:
            if not autostart_mod.is_enabled():
                result = autostart_mod.set_enabled(True)
                logger.info("Start-at-login ensure: %s", result)
        # If the user turned it off in Preferences, leave it disabled.

    def _handle_signal(self, signum, frame):
        logger.info(f"Received signal {signum}, shutting down...")
        self.stop()
        sys.exit(0)

    def start(self, *, pid_already_claimed: bool = False):
        try:
            if pid_already_claimed:
                self._pid_claimed = True
            else:
                ok, msg = claim_pid_file(self.pid_file)
                if not ok:
                    self._exit_already_running(msg)
                self._pid_claimed = True
                logger.info(msg)
            # Drop stale clipvault.desktop that made a second app-grid icon.
            with contextlib.suppress(Exception):
                from .desktop_cleanup import cleanup_legacy_desktop_files

                cleanup_legacy_desktop_files()
            # Spawn tray only after we own the single-instance lock.
            if self.tray is not None:
                with contextlib.suppress(Exception):
                    self.tray.start()
            # Honor Start-at-login preference (default on after package install).
            with contextlib.suppress(Exception):
                self._ensure_login_autostart()
            # Keep GtkApplication alive with no visible windows (tray/daemon mode).
            self.app.hold()
            self._holding_app = True
            self.monitor.start()
            # Periodic auto-lock check
            GLib.timeout_add_seconds(30, self._tick_auto_lock)
            logger.info("ClipVault daemon started")
            self.app.run(None)
        except SystemExit:
            raise
        except Exception as e:
            logger.error(f"Daemon failed: {e}", exc_info=True)
            raise
        finally:
            self.stop()

    def _exit_already_running(self, msg: str) -> None:
        """Refuse a second instance without touching the other process's resources."""
        logger.error(msg)
        print(msg, file=sys.stderr)
        print(
            "Stop it with: clipvault stop  OR  systemctl --user stop clipvault",
            file=sys.stderr,
        )
        # Kill any tray helper we may have spawned before noticing the conflict.
        with contextlib.suppress(Exception):
            if getattr(self, "tray", None):
                self.tray.stop()
        # Do not run full stop() — another process owns the PID file / monitors.
        self._stopped = True
        self._pid_claimed = False
        sys.exit(EXIT_ALREADY_RUNNING)

    def _tick_auto_lock(self):
        self.lock_mgr.check_auto_lock()
        return True  # keep timer

    def stop(self):
        if self._stopped:
            return
        self._stopped = True
        logger.info("Stopping daemon...")
        with contextlib.suppress(Exception):
            if getattr(self, "tray", None):
                self.tray.stop()
        with contextlib.suppress(Exception):
            self.monitor.stop()
        if getattr(self, "_ext_loaded_watch", 0):
            from . import extension as ext_mod

            ext_mod.unwatch_extension_loaded(self._ext_loaded_watch)
            self._ext_loaded_watch = 0
        self._ext_settings_watch = None
        with contextlib.suppress(Exception):
            self.memory_store.clear()
        with contextlib.suppress(Exception):
            self.crypto.secure_clear()
        if self._holding_app and getattr(self, "app", None) is not None:
            with contextlib.suppress(Exception):
                self.app.release()
            self._holding_app = False
        if self._pid_claimed:
            remove_pid_file(self.pid_file)
            self._pid_claimed = False
        logger.info("Daemon stopped")


def main():
    log_dir = Path.home() / ".local" / "share" / "clipvault"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[
            logging.FileHandler(log_dir / "daemon.log"),
            logging.StreamHandler(),
        ],
    )
    # Single-instance lock BEFORE keyring / monitor / tray side effects.
    ok, msg = claim_pid_file(pid_file_path())
    if not ok:
        logging.getLogger(__name__).error(msg)
        print(msg, file=sys.stderr)
        print(
            "Stop it with: clipvault stop  OR  systemctl --user stop clipvault",
            file=sys.stderr,
        )
        sys.exit(EXIT_ALREADY_RUNNING)
    logging.getLogger(__name__).info(msg)
    try:
        ClipVaultDaemon().start(pid_already_claimed=True)
    except SystemExit:
        raise
    except BaseException:
        # We claimed the PID before constructing the daemon; drop it on init failure.
        with contextlib.suppress(Exception):
            remove_pid_file(pid_file_path())
        raise


if __name__ == "__main__":
    main()
