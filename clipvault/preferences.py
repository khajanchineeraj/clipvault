"""Preferences window for ClipVault."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
import logging

from gi.repository import Adw, Gtk

from .config import Config
from .icons import install_icon_theme, make_image
from .shortcuts import DEFAULT_BINDING, ShortcutManager

logger = logging.getLogger(__name__)


class PreferencesWindow(Adw.PreferencesWindow):
    """Preferences window with sidebar navigation."""

    def __init__(self, parent, config: Config, storage_stats: dict, lock_mgr=None, daemon=None):
        super().__init__()
        self.config = config
        self.storage_stats = storage_stats
        self.lock_mgr = lock_mgr
        self.daemon = daemon

        self.set_title("ClipVault Preferences")
        self.set_default_size(700, 600)
        if parent:
            self.set_transient_for(parent)
        self.set_modal(True)

        install_icon_theme()

        self._add_privacy_page()
        self._add_general_page()
        self._add_security_page()
        self._add_shortcuts_page()
        self._add_about_page()

    def _add_privacy_page(self):
        page = Adw.PreferencesPage()
        page.set_title("Privacy")
        page.set_icon_name("security-medium-symbolic")

        general_group = Adw.PreferencesGroup()
        general_group.set_title("General privacy")
        general_group.set_description("Control what ClipVault records and shares.")

        mask_row = Adw.SwitchRow()
        mask_row.set_title("Auto-mask passwords and secrets")
        mask_row.set_subtitle(
            "When on (default), ClipVault hides text that looks like a password or "
            "secret in the window and tray. Per-item Always mask / Always show still apply. "
            "Show everything overrides this entirely."
        )
        mask_row.set_active(self.config.auto_mask_secrets)
        mask_row.connect(
            "notify::active", lambda r, _: self.config.set("auto_mask_secrets", r.get_active())
        )
        general_group.add(mask_row)

        show_all_row = Adw.SwitchRow()
        show_all_row.set_title("Show everything (no masking)")
        show_all_row.set_subtitle(
            "Personal/home use only. When on, nothing is masked anywhere — window, tray, "
            "and previews — including items set to Always mask. Does not change how items "
            "are stored. Off by default; asks for confirmation once."
        )
        show_all_row.set_active(self.config.show_everything)
        show_all_row.connect("notify::active", self._on_show_everything_changed)
        general_group.add(show_all_row)
        self._show_everything_row = show_all_row

        skip_pm_row = Adw.SwitchRow()
        skip_pm_row.set_title("Skip password manager copies")
        skip_pm_row.set_subtitle(
            "Ignore KeePassXC / Bitwarden offers entirely (default: capture and mask)"
        )
        skip_pm_row.set_active(self.config.skip_password_managers)
        skip_pm_row.connect(
            "notify::active", lambda r, _: self.config.set("skip_password_managers", r.get_active())
        )
        general_group.add(skip_pm_row)

        duration_row = Adw.ComboRow()
        duration_row.set_title("Incognito duration")
        duration_row.set_subtitle("Default when enabling from the tray; the window asks each time")
        duration_model = Gtk.StringList.new(
            ["Until I turn it off", "5 minutes", "15 minutes", "30 minutes", "60 minutes"]
        )
        duration_row.set_model(duration_model)
        _dur_map = [None, 5, 15, 30, 60]
        cur = self.config.incognito_duration_minutes
        try:
            duration_row.set_selected(_dur_map.index(cur))
        except ValueError:
            duration_row.set_selected(0)

        def _on_duration(_row, _pspec):
            idx = int(duration_row.get_selected())
            self.config.set(
                "incognito_duration_minutes",
                _dur_map[idx] if idx < len(_dur_map) else None,
            )

        duration_row.connect("notify::selected", _on_duration)
        general_group.add(duration_row)

        incognito_row = Adw.SwitchRow()
        incognito_row.set_title("Incognito mode")
        incognito_row.set_subtitle(
            "Don't record clipboard history while enabled (ends at logout or when the timer expires)"
        )
        incognito_row.set_active(self.config.incognito_mode)
        incognito_row.connect("notify::active", self._on_incognito_changed)
        general_group.add(incognito_row)

        # Memory-only sensitive
        mem_row = Adw.SwitchRow()
        mem_row.set_title("Memory-only sensitive items")
        mem_row.set_subtitle(
            "Keep detected secrets in RAM only (never written to disk). "
            "They vanish on logout/reboot. Pinning asks before saving encrypted."
        )
        mem_row.set_active(self.config.memory_only_sensitive)
        mem_row.connect(
            "notify::active", lambda r, _: self.config.set("memory_only_sensitive", r.get_active())
        )
        general_group.add(mem_row)

        # Auto-clear sensitive clipboard
        clear_row = Adw.ComboRow()
        clear_row.set_title("Auto-clear sensitive clipboard")
        clear_row.set_subtitle(
            "After copying or pasting a sensitive item, clear the live clipboard "
            "if it still holds that same item"
        )
        clear_options = [
            ("Off", 0),
            ("10 seconds", 10),
            ("30 seconds", 30),
            ("60 seconds", 60),
            ("120 seconds", 120),
        ]
        clear_model = Gtk.StringList()
        for label, _ in clear_options:
            clear_model.append(label)
        clear_row.set_model(clear_model)
        current = self.config.auto_clear_seconds
        selected = 2  # default 30s
        for i, (_, secs) in enumerate(clear_options):
            if secs == current:
                selected = i
                break
        clear_row.set_selected(selected)
        clear_row.connect(
            "notify::selected",
            lambda row, _, opts=clear_options: self._on_auto_clear_changed(row, opts),
        )
        general_group.add(clear_row)

        # Auto-delete history
        auto_delete_row = Adw.ComboRow()
        auto_delete_row.set_title("Auto-delete items after")
        auto_delete_row.set_subtitle("Old clipboard items will be removed automatically")
        delete_options = [
            ("Never", None),
            ("1 day", 1),
            ("7 days", 7),
            ("30 days", 30),
            ("90 days", 90),
        ]
        delete_model = Gtk.StringList()
        for label, _ in delete_options:
            delete_model.append(label)
        auto_delete_row.set_model(delete_model)
        cur_days = self.config.auto_expire_days
        sel = 0
        for i, (_, days) in enumerate(delete_options):
            if days == cur_days:
                sel = i
                break
        auto_delete_row.set_selected(sel)
        auto_delete_row.connect(
            "notify::selected",
            lambda row, _, opts=delete_options: self.config.set(
                "auto_expire_days", opts[row.get_selected()][1]
            ),
        )
        general_group.add(auto_delete_row)
        page.add(general_group)

        # Ignored apps
        ignored_group = Adw.PreferencesGroup()
        ignored_group.set_title("Ignored apps")
        ignored_group.set_description("Clipboard data from these apps will not be saved.")
        for app_name in self.config.ignored_apps:
            app_row = Adw.ActionRow()
            app_row.set_title(app_name)
            badge = Gtk.Label(label="Ignored")
            badge.add_css_class("dim-label")
            app_row.add_suffix(badge)
            ignored_group.add(app_row)
        page.add(ignored_group)
        self.add(page)

    def _add_general_page(self):
        page = Adw.PreferencesPage()
        page.set_title("General")
        page.set_icon_name("preferences-other-symbolic")

        startup_group = Adw.PreferencesGroup()
        startup_group.set_title("Startup")
        startup_group.set_description(
            "Start ClipVault when you log in (systemd user unit, or XDG autostart)."
        )
        autostart_row = Adw.SwitchRow()
        autostart_row.set_title("Start at login")
        try:
            from .autostart import is_enabled as autostart_is_enabled
            from .autostart import set_enabled as autostart_set_enabled

            autostart_row.set_active(autostart_is_enabled())

            def _on_autostart_toggled(row, _pspec):
                want = row.get_active()
                result = autostart_set_enabled(want)
                if not result.get("ok"):
                    # Revert UI to actual state on failure
                    row.set_active(autostart_is_enabled())
                elif self.config is not None:
                    self.config.set("start_at_login", want)

            autostart_row.connect("notify::active", _on_autostart_toggled)
        except Exception:
            autostart_row.set_sensitive(False)
            autostart_row.set_subtitle("Autostart unavailable in this environment")
        startup_group.add(autostart_row)
        page.add(startup_group)

        history_group = Adw.PreferencesGroup()
        history_group.set_title("History")

        max_history_row = Adw.SpinRow.new_with_range(100, 10000, 100)
        max_history_row.set_title("Maximum history entries")
        max_history_row.set_value(self.config.max_history)
        max_history_row.connect(
            "notify::value", lambda r, _: self.config.set("max_history", int(r.get_value()))
        )
        history_group.add(max_history_row)

        stats_row = Adw.ActionRow()
        stats_row.set_title("Current statistics")
        stats_row.set_subtitle(
            f"{self.storage_stats.get('total', 0)} total · "
            f"{self.storage_stats.get('text', 0)} text · "
            f"{self.storage_stats.get('images', 0)} images · "
            f"{self.storage_stats.get('pinned', 0)} pinned"
        )
        history_group.add(stats_row)
        page.add(history_group)
        self.add(page)

    def _add_security_page(self):
        page = Adw.PreferencesPage()
        page.set_title("Security")
        page.set_icon_name("security-high-symbolic")

        # Panic wipe first — always visible without scrolling
        panic_group = Adw.PreferencesGroup()
        panic_group.set_title("Panic wipe")
        panic_group.set_description(
            "Destroys all history, memory items, and the encryption key. "
            "SSD wear-levelling means overwrite isn't guaranteed — destroying the key "
            "is the real protection."
        )
        panic_row = Adw.ActionRow()
        panic_row.set_title("Securely wipe everything")
        panic_row.set_subtitle("Requires confirmation. Cannot be undone.")
        panic_btn = Gtk.Button(label="Panic Wipe")
        panic_btn.add_css_class("destructive-action")
        panic_btn.set_valign(Gtk.Align.CENTER)
        panic_btn.connect("clicked", self._on_panic_clicked)
        panic_row.add_suffix(panic_btn)
        panic_group.add(panic_row)
        page.add(panic_group)

        security_group = Adw.PreferencesGroup()
        security_group.set_title("Protect your clipboard history")

        encrypt_row = Adw.ActionRow()
        encrypt_row.set_title("Encrypt history (keyring key)")
        encrypt_row.set_subtitle("Clipboard history is encrypted with your keyring key")
        encrypt_row.add_prefix(make_image("security", size=16))
        enabled_label = Gtk.Label(label="Enabled")
        enabled_label.add_css_class("success")
        encrypt_row.add_suffix(enabled_label)
        security_group.add(encrypt_row)

        network_row = Adw.ActionRow()
        network_row.set_title("Network access")
        network_row.set_subtitle("No internet connection, telemetry, or remote resources")
        network_row.add_prefix(make_image("network-offline", size=16))
        blocked = Gtk.Label(label="Blocked")
        blocked.add_css_class("error")
        network_row.add_suffix(blocked)
        security_group.add(network_row)

        clear_row = Adw.ActionRow()
        clear_row.set_title("Clear history (keep pinned)")
        clear_btn = Gtk.Button(label="Clear History")
        clear_btn.set_valign(Gtk.Align.CENTER)
        clear_btn.add_css_class("destructive-action")
        clear_btn.connect("clicked", self._on_secure_clear)
        clear_row.add_suffix(clear_btn)
        security_group.add(clear_row)
        page.add(security_group)

        # App lock
        lock_group = Adw.PreferencesGroup()
        lock_group.set_title("App lock")
        lock_group.set_description(
            "UI lock only — does not protect against processes running as your user. "
            "Encryption at rest is the real protection for disk access."
        )

        lock_row = Adw.SwitchRow()
        lock_row.set_title("Require unlock to view history")
        lock_row.set_subtitle("Off by default. When on, popup shows an unlock screen.")
        lock_row.set_active(bool(self.lock_mgr and self.lock_mgr.lock_enabled))
        lock_row.connect("notify::active", self._on_lock_toggled)
        lock_group.add(lock_row)

        self.pin_row = Adw.EntryRow()
        self.pin_row.set_title("Set PIN (min 4 chars)")
        self.pin_row.set_sensitive(not (self.lock_mgr and self.lock_mgr.lock_enabled))
        lock_group.add(self.pin_row)

        auto_lock_row = Adw.SpinRow.new_with_range(0, 120, 1)
        auto_lock_row.set_title("Auto-lock after idle (minutes)")
        auto_lock_row.set_subtitle(
            "0 disables idle auto-lock. Also locks on screen lock and suspend."
        )
        mins = self.lock_mgr.auto_lock_minutes if self.lock_mgr else 5
        auto_lock_row.set_value(mins)
        auto_lock_row.connect("notify::value", self._on_auto_lock_changed)
        lock_group.add(auto_lock_row)
        page.add(lock_group)

        self._security_page = page
        self.add(page)

    def _add_shortcuts_page(self):
        page = Adw.PreferencesPage()
        page.set_title("Shortcuts")
        page.set_icon_name("input-keyboard-symbolic")

        group = Adw.PreferencesGroup()
        group.set_title("Keyboard shortcuts")
        group.set_description(
            "ClipVault registers a GNOME custom keybinding. "
            "Super+V opens the message tray by default on Ubuntu, so Ctrl+Alt+V is used unless you move it."
        )

        current = self.config.keyboard_shortcut
        shortcut_row = Adw.ActionRow()
        shortcut_row.set_title("Show / toggle clipboard history")
        # Escape < > so Pango doesn't treat accelerators as markup
        safe = current.replace("<", "&lt;").replace(">", "&gt;")
        shortcut_row.set_subtitle(f"Current: {safe} → clipvault show")

        change_btn = Gtk.Button(label="Change…")
        change_btn.set_valign(Gtk.Align.CENTER)
        change_btn.connect("clicked", self._on_change_shortcut)
        shortcut_row.add_suffix(change_btn)

        install_btn = Gtk.Button(label="Install / Repair")
        install_btn.set_valign(Gtk.Align.CENTER)
        install_btn.connect("clicked", self._on_install_shortcut)
        shortcut_row.add_suffix(install_btn)

        group.add(shortcut_row)

        help_row = Adw.ActionRow()
        help_row.set_title("CLI")
        help_row.set_subtitle("clipvault shortcut install | clipvault shortcut remove")
        group.add(help_row)

        page.add(group)
        self.add(page)

    def _add_about_page(self):
        page = Adw.PreferencesPage()
        page.set_title("About")
        page.set_icon_name("help-about-symbolic")
        about_group = Adw.PreferencesGroup()
        app_row = Adw.ActionRow()
        from . import PROJECT_URL, __version__

        app_row.set_title("ClipVault")
        app_row.set_subtitle(f"Version {__version__}")
        about_group.add(app_row)
        url_row = Adw.ActionRow()
        url_row.set_title("Project")
        url_row.set_subtitle(PROJECT_URL)
        about_group.add(url_row)
        from . import TAGLINE

        self.tagline_row = Adw.ActionRow()
        self.tagline_row.set_title("Privacy")
        self.tagline_row.set_subtitle(TAGLINE)
        about_group.add(self.tagline_row)
        license_row = Adw.ActionRow()
        license_row.set_title("License")
        license_row.set_subtitle("GPL-3.0-or-later · Open Source")
        about_group.add(license_row)
        page.add(about_group)
        self.add(page)

    def _on_show_everything_changed(self, row, _):
        want = row.get_active()
        if want and not self.config.show_everything:
            dialog = Adw.MessageDialog.new(self)
            dialog.set_heading("Show everything?")
            dialog.set_body(
                "Secrets and passwords will be visible in plaintext in the history "
                "window, tray menu, and previews — including items marked Always mask. "
                "Only enable this on a personal/home machine you trust."
            )
            dialog.add_response("cancel", "Cancel")
            dialog.add_response("enable", "Show everything")
            dialog.set_response_appearance("enable", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("cancel")

            def on_resp(d, response):
                if response == "enable":
                    self.config.set("show_everything", True)
                    self._after_masking_mode_change()
                else:
                    row.handler_block_by_func(self._on_show_everything_changed)
                    row.set_active(False)
                    row.handler_unblock_by_func(self._on_show_everything_changed)

            dialog.connect("response", on_resp)
            dialog.present()
            return
        if not want:
            self.config.set("show_everything", False)
            self._after_masking_mode_change()

    def _after_masking_mode_change(self):
        if self.daemon and getattr(self.daemon, "app", None):
            app = self.daemon.app
            if getattr(app, "window", None):
                app.window.refresh_history()
            if hasattr(app, "refresh_tray_recent"):
                app.refresh_tray_recent()

    def _on_incognito_changed(self, row, _):
        paused = row.get_active()
        if self.daemon and hasattr(self.daemon, "enable_incognito"):
            if paused:
                self.daemon.enable_incognito(self.config.incognito_duration_minutes)
            else:
                self.daemon.disable_incognito()
            return
        self.config.set("incognito_mode", paused)
        if self.daemon and self.daemon.monitor:
            self.daemon.monitor.set_paused(paused)

    def _on_auto_clear_changed(self, row, options):
        _, secs = options[row.get_selected()]
        self.config.set("auto_clear_seconds", secs)
        if self.daemon and self.daemon.auto_clear:
            self.daemon.auto_clear.set_timeout(secs)

    def _on_lock_toggled(self, row, _):
        if not self.lock_mgr:
            return
        want = row.get_active()
        # Adw.SwitchRow notifies again after a programmatic revert, even with this
        # handler blocked. A switch that already matches the lock is that echo, not
        # the user; acting on it flipped the switch back and forth forever (CV-20).
        if want == bool(self.lock_mgr.lock_enabled):
            return
        if want:
            pin = self.pin_row.get_text().strip()
            if len(pin) < 4:
                self._set_lock_row(row, False)
                self.pin_row.set_title("Set PIN (min 4 chars) — required to enable")
                return
            try:
                self.lock_mgr.enable_lock(use_system_auth=False, pin=pin)
                self.pin_row.set_text("")
                self.pin_row.set_sensitive(False)
            except Exception as e:
                logger.error(f"Enable lock failed: {e}")
                self._set_lock_row(row, False)
        else:
            self._confirm_lock_off(row)

    def _set_lock_row(self, row, active: bool):
        row.handler_block_by_func(self._on_lock_toggled)
        row.set_active(active)
        row.handler_unblock_by_func(self._on_lock_toggled)

    def _confirm_lock_off(self, row):
        """Turn the lock off only with the current PIN or password (CV-20)."""
        # The switch stays on until the credential is accepted.
        self._set_lock_row(row, True)

        dialog = Adw.MessageDialog.new(self)
        dialog.set_heading("Turn off app lock?")
        dialog.set_body(
            "Enter your current PIN or password.\n\nForgot it? Stop ClipVault "
            f"(clipvault stop), delete {' and '.join(map(str, self.lock_mgr.recovery_files()))}, "
            "then start ClipVault again."
        )
        entry = Gtk.PasswordEntry()
        entry.set_show_peek_icon(True)
        entry.set_property("activates-default", True)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("off", "Turn off")
        dialog.set_response_appearance("off", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("off")
        dialog.set_close_response("cancel")

        def on_resp(d, response):
            credential = entry.get_text()
            entry.set_text("")
            if response != "off":
                return
            ok, msg = self.lock_mgr.disable_lock(credential)
            if ok:
                self._set_lock_row(row, False)
                self.pin_row.set_sensitive(True)
            else:
                self.add_toast(Adw.Toast.new(msg))

        dialog.connect("response", on_resp)
        self._lock_off_entry = entry
        dialog.present()

    def _on_auto_lock_changed(self, row, _):
        if self.lock_mgr:
            self.lock_mgr.set_auto_lock_minutes(int(row.get_value()))

    def _on_panic_clicked(self, button):
        if self.daemon and hasattr(self.daemon, "app"):
            self.daemon.app.activate_action("panic", None)

    def _on_secure_clear(self, button):
        if self.daemon and self.daemon.storage:
            self.daemon.storage.clear_history(keep_pinned=True)
            if self.daemon.memory_store:
                self.daemon.memory_store.clear()

    def _on_install_shortcut(self, button):
        mgr = ShortcutManager()
        result = mgr.install(binding=self.config.keyboard_shortcut or DEFAULT_BINDING)
        self.config.set("keyboard_shortcut", result["binding"])
        logger.info(f"Shortcut installed: {result}")

    def _on_change_shortcut(self, button):
        # Simple cycle between common bindings
        options = ["<Control><Alt>v", "<Super>v", "<Control><Shift>v", "<Alt>v"]
        current = self.config.keyboard_shortcut
        try:
            idx = options.index(current)
            nxt = options[(idx + 1) % len(options)]
        except ValueError:
            nxt = DEFAULT_BINDING
        mgr = ShortcutManager()
        result = mgr.install(binding=nxt, move_super_v=(nxt == "<Super>v"))
        self.config.set("keyboard_shortcut", result["binding"])
        logger.info(f"Shortcut changed: {result}")
