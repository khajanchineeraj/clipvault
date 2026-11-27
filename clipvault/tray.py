"""System tray indicator for ClipVault."""

import gi

gi.require_version("Gtk", "4.0")
import logging

from gi.repository import Gtk

logger = logging.getLogger(__name__)


class TrayIndicator:
    """System tray indicator using AppIndicator."""

    def __init__(
        self,
        app,
        on_toggle_pause=None,
        on_show_window=None,
        on_clear_history=None,
        on_show_preferences=None,
        on_quit=None,
        on_panic=None,
        lock_mgr=None,
    ):
        self.app = app
        self.on_toggle_pause = on_toggle_pause
        self.on_show_window = on_show_window
        self.on_clear_history = on_clear_history
        self.on_show_preferences = on_show_preferences
        self.on_quit = on_quit
        self.on_panic = on_panic
        self.lock_mgr = lock_mgr
        self.paused = False
        self.indicator = None
        self.pause_item = None

        try:
            gi.require_version("AppIndicator3", "0.1")
            from gi.repository import AppIndicator3

            self.indicator = AppIndicator3.Indicator.new(
                "clipvault",
                "edit-paste-symbolic",
                AppIndicator3.IndicatorCategory.APPLICATION_STATUS,
            )
            self.indicator.set_status(AppIndicator3.IndicatorStatus.ACTIVE)
            self.indicator.set_title("ClipVault")
            self.menu = self._build_menu()
            self.indicator.set_menu(self.menu)
            logger.info("Tray indicator initialized")
        except (ImportError, ValueError) as e:
            logger.warning(f"AppIndicator not available: {e}")
            self.indicator = None

    def _build_menu(self):
        menu = Gtk.Menu()

        status_item = Gtk.MenuItem(label="Encrypted · Offline · No AI")
        status_item.set_sensitive(False)
        menu.append(status_item)
        menu.append(Gtk.SeparatorMenuItem())

        open_item = Gtk.MenuItem(label="Open ClipVault")
        open_item.connect("activate", lambda *_: self.on_show_window and self.on_show_window())
        menu.append(open_item)

        menu.append(Gtk.SeparatorMenuItem())

        self.pause_item = Gtk.CheckMenuItem(label="Pause recording (Incognito)")
        self.pause_item.set_active(self.paused)
        self.pause_item.connect("toggled", self._on_pause_toggled)
        menu.append(self.pause_item)

        menu.append(Gtk.SeparatorMenuItem())

        clear_item = Gtk.MenuItem(label="Clear history...")
        clear_item.connect("activate", lambda *_: self.on_clear_history and self.on_clear_history())
        menu.append(clear_item)

        panic_item = Gtk.MenuItem(label="Panic wipe...")
        panic_item.connect("activate", lambda *_: self.on_panic and self.on_panic())
        menu.append(panic_item)

        menu.append(Gtk.SeparatorMenuItem())

        prefs_item = Gtk.MenuItem(label="Preferences")
        prefs_item.connect(
            "activate", lambda *_: self.on_show_preferences and self.on_show_preferences()
        )
        menu.append(prefs_item)

        about_item = Gtk.MenuItem(label="About")
        about_item.connect("activate", lambda *_: self.app.activate_action("about", None))
        menu.append(about_item)

        menu.append(Gtk.SeparatorMenuItem())

        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", lambda *_: self.on_quit and self.on_quit())
        menu.append(quit_item)

        menu.show_all()
        return menu

    def _on_pause_toggled(self, item):
        self.paused = item.get_active()
        if self.on_toggle_pause:
            self.on_toggle_pause(self.paused)

    def set_paused(self, paused: bool):
        self.paused = paused
        if self.pause_item:
            self.pause_item.set_active(paused)

    def is_available(self) -> bool:
        return self.indicator is not None
