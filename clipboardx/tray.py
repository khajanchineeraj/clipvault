"""System tray indicator for ClipboardX."""

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('AppIndicator3', '0.1')
from gi.repository import Gtk, Gio
import logging

logger = logging.getLogger(__name__)


class TrayIndicator:
    """System tray indicator using AppIndicator."""
    
    def __init__(self, app, on_toggle_pause=None, on_show_window=None,
                 on_clear_history=None, on_show_preferences=None, on_quit=None):
        """Initialize tray indicator.
        
        Args:
            app: GTK application
            on_toggle_pause: Callback for pause toggle
            on_show_window: Callback to show main window
            on_clear_history: Callback to clear history
            on_show_preferences: Callback to show preferences
            on_quit: Callback to quit application
        """
        self.app = app
        self.on_toggle_pause = on_toggle_pause
        self.on_show_window = on_show_window
        self.on_clear_history = on_clear_history
        self.on_show_preferences = on_show_preferences
        self.on_quit = on_quit
        
        self.paused = False
        self.indicator = None
        
        try:
            from gi.repository import AppIndicator3
            
            self.indicator = AppIndicator3.Indicator.new(
                "clipboardx",
                "edit-paste-symbolic",
                AppIndicator3.IndicatorCategory.APPLICATION_STATUS
            )
            self.indicator.set_status(AppIndicator3.IndicatorStatus.ACTIVE)
            self.indicator.set_title("ClipboardX")
            
            # Build menu
            self.menu = self._build_menu()
            self.indicator.set_menu(self.menu)
            
            logger.info("Tray indicator initialized")
            
        except (ImportError, ValueError) as e:
            logger.warning(f"AppIndicator not available: {e}")
            self.indicator = None
    
    def _build_menu(self):
        """Build tray menu."""
        menu = Gtk.Menu()
        
        # Status item (non-interactive)
        status_item = Gtk.MenuItem(label="🔒 Encrypted · 🌐 Offline · 🚫 No AI")
        status_item.set_sensitive(False)
        menu.append(status_item)
        
        menu.append(Gtk.SeparatorMenuItem())
        
        # Open window
        open_item = Gtk.MenuItem(label="Open ClipboardX")
        open_item.connect("activate", self._on_open_clicked)
        menu.append(open_item)
        
        menu.append(Gtk.SeparatorMenuItem())
        
        # Pause/Resume toggle
        self.pause_item = Gtk.CheckMenuItem(label="Pause recording (Incognito)")
        self.pause_item.set_active(self.paused)
        self.pause_item.connect("toggled", self._on_pause_toggled)
        menu.append(self.pause_item)
        
        menu.append(Gtk.SeparatorMenuItem())
        
        # Clear history
        clear_item = Gtk.MenuItem(label="Clear history...")
        clear_item.connect("activate", self._on_clear_clicked)
        menu.append(clear_item)
        
        menu.append(Gtk.SeparatorMenuItem())
        
        # Preferences
        prefs_item = Gtk.MenuItem(label="Preferences")
        prefs_item.connect("activate", self._on_preferences_clicked)
        menu.append(prefs_item)
        
        # About
        about_item = Gtk.MenuItem(label="About")
        about_item.connect("activate", self._on_about_clicked)
        menu.append(about_item)
        
        menu.append(Gtk.SeparatorMenuItem())
        
        # Quit
        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", self._on_quit_clicked)
        menu.append(quit_item)
        
        menu.show_all()
        return menu
    
    def _on_open_clicked(self, item):
        """Handle open window click."""
        if self.on_show_window:
            self.on_show_window()
    
    def _on_pause_toggled(self, item):
        """Handle pause toggle."""
        self.paused = item.get_active()
        if self.on_toggle_pause:
            self.on_toggle_pause(self.paused)
    
    def _on_clear_clicked(self, item):
        """Handle clear history click."""
        if self.on_clear_history:
            self.on_clear_history()
    
    def _on_preferences_clicked(self, item):
        """Handle preferences click."""
        if self.on_show_preferences:
            self.on_show_preferences()
    
    def _on_about_clicked(self, item):
        """Handle about click."""
        # Trigger app's about action
        self.app.activate_action("about", None)
    
    def _on_quit_clicked(self, item):
        """Handle quit click."""
        if self.on_quit:
            self.on_quit()
    
    def set_paused(self, paused: bool):
        """Update pause state."""
        self.paused = paused
        if self.pause_item:
            self.pause_item.set_active(paused)
    
    def is_available(self) -> bool:
        """Check if tray indicator is available."""
        return self.indicator is not None
