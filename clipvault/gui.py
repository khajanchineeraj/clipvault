"""GTK4/Libadwaita GUI for ClipVault."""

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gtk, Adw, GdkPixbuf, GLib, Gio, Gdk
import logging
from datetime import datetime
from typing import Optional
from .storage import ClipboardStorage
from .monitor import ClipboardMonitor
from .secrets import SecretDetector

logger = logging.getLogger(__name__)


class ClipboardHistoryRow(Gtk.ListBoxRow):
    """Row widget for displaying a clipboard history entry."""
    
    def __init__(self, entry: dict, storage: ClipboardStorage, monitor: ClipboardMonitor,
                 secret_detector: SecretDetector, enable_masking: bool = True):
        super().__init__()
        self.entry = entry
        self.storage = storage
        self.monitor = monitor
        self.secret_detector = secret_detector
        self.enable_masking = enable_masking
        self.revealed = False
        
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        
        # Content area
        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content_box.set_hexpand(True)
        
        if entry["type"] == "text":
            # Text preview (with masking for sensitive content)
            text = entry.get("text", "")
            marked_sensitive = entry.get("marked_sensitive", False)
            
            # Check if should be masked
            should_mask = self.secret_detector.should_mask_in_ui(
                text, marked_sensitive, self.enable_masking
            )
            
            if should_mask and not self.revealed:
                preview = self.secret_detector.get_masked_preview(text, preview_chars=4)
            else:
                preview = text.replace('\n', ' ')[:100]
                if len(text) > 100:
                    preview += "..."
            
            self.text_label = Gtk.Label(label=preview)
            self.text_label.set_xalign(0)
            self.text_label.set_ellipsize(3)  # ELLIPSIZE_END
            self.text_label.add_css_class("clipboard-text")
            
            # Add click handler for reveal
            if should_mask:
                gesture = Gtk.GestureClick.new()
                gesture.connect("pressed", self._on_reveal_clicked)
                self.text_label.add_controller(gesture)
                self.text_label.set_tooltip_text("Click to reveal")
            
            content_box.append(self.text_label)
            
        else:
            # Image indicator
            image_label = Gtk.Label(label=f"🖼️  Image ({entry['type']})")
            image_label.set_xalign(0)
            image_label.add_css_class("clipboard-image")
            content_box.append(image_label)
        
        # Timestamp
        try:
            dt = datetime.fromisoformat(entry["timestamp"])
            time_str = dt.strftime("%H:%M:%S")
        except:
            time_str = "Unknown"
        
        time_label = Gtk.Label(label=time_str)
        time_label.set_xalign(0)
        time_label.add_css_class("dim-label")
        time_label.add_css_class("caption")
        content_box.append(time_label)
        
        box.append(content_box)
        
        # Action buttons
        action_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        
        # Sensitive button (only for text)
        if entry["type"] == "text":
            sensitive_button = Gtk.Button()
            sensitive_icon = "view-conceal-symbolic" if marked_sensitive else "view-reveal-symbolic"
            sensitive_button.set_icon_name(sensitive_icon)
            sensitive_button.set_tooltip_text("Mark as sensitive" if not marked_sensitive else "Mark as not sensitive")
            sensitive_button.add_css_class("flat")
            if marked_sensitive:
                sensitive_button.add_css_class("warning")
            sensitive_button.connect("clicked", self._on_sensitive_clicked)
            action_box.append(sensitive_button)
        
        # Pin button
        pin_button = Gtk.Button()
        pin_icon = "pin-symbolic" if entry["pinned"] else "pin-symbolic"
        pin_button.set_icon_name(pin_icon)
        pin_button.set_tooltip_text("Pin" if not entry["pinned"] else "Unpin")
        pin_button.add_css_class("flat")
        if entry["pinned"]:
            pin_button.add_css_class("accent")
        pin_button.connect("clicked", self._on_pin_clicked)
        action_box.append(pin_button)
        
        # Delete button
        delete_button = Gtk.Button()
        delete_button.set_icon_name("user-trash-symbolic")
        delete_button.set_tooltip_text("Delete")
        delete_button.add_css_class("flat")
        delete_button.add_css_class("destructive-action")
        delete_button.connect("clicked", self._on_delete_clicked)
        action_box.append(delete_button)
        
        box.append(action_box)
        self.set_child(box)
    
    def _on_reveal_clicked(self, gesture, n_press, x, y):
        """Handle reveal click for masked content."""
        self.revealed = not self.revealed
        
        text = self.entry.get("text", "")
        if self.revealed:
            preview = text.replace('\n', ' ')[:100]
            if len(text) > 100:
                preview += "..."
            self.text_label.set_label(preview)
            self.text_label.set_tooltip_text("Click to hide")
        else:
            marked_sensitive = self.entry.get("marked_sensitive", False)
            preview = self.secret_detector.get_masked_preview(text, preview_chars=4)
            self.text_label.set_label(preview)
            self.text_label.set_tooltip_text("Click to reveal")
    
    def _on_sensitive_clicked(self, button):
        """Handle sensitive mark button click."""
        new_status = self.storage.toggle_sensitive(self.entry["id"])
        self.entry["marked_sensitive"] = new_status
        
        # Update button appearance
        if new_status:
            button.set_icon_name("view-conceal-symbolic")
            button.add_css_class("warning")
            button.set_tooltip_text("Mark as not sensitive")
        else:
            button.set_icon_name("view-reveal-symbolic")
            button.remove_css_class("warning")
            button.set_tooltip_text("Mark as sensitive")
        
        # Refresh list to update masking
        parent = self.get_parent()
        if parent and hasattr(parent, "refresh"):
            parent.refresh()
    
    def _on_pin_clicked(self, button):
        """Handle pin button click."""
        new_status = self.storage.toggle_pin(self.entry["id"])
        self.entry["pinned"] = new_status
        
        # Update button appearance
        if new_status:
            button.add_css_class("accent")
            button.set_tooltip_text("Unpin")
        else:
            button.remove_css_class("accent")
            button.set_tooltip_text("Pin")
        
        # Refresh list to reorder
        parent = self.get_parent()
        if parent and hasattr(parent, "refresh"):
            parent.refresh()
    
    def _on_delete_clicked(self, button):
        """Handle delete button click."""
        self.storage.delete_entry(self.entry["id"])
        
        # Remove from list
        parent = self.get_parent()
        if parent:
            parent.remove(self)


class ClipboardHistoryWindow(Adw.ApplicationWindow):
    """Main window for clipboard history."""
    
    def __init__(self, app, storage: ClipboardStorage, monitor: ClipboardMonitor,
                 secret_detector: SecretDetector):
        super().__init__(application=app)
        self.storage = storage
        self.monitor = monitor
        self.secret_detector = secret_detector
        self.enable_masking = True  # TODO: Load from config
        
        self.set_title("ClipVault")
        self.set_default_size(600, 500)
        
        # Create header bar
        header = Adw.HeaderBar()
        
        # Clear button
        clear_button = Gtk.Button()
        clear_button.set_icon_name("edit-clear-all-symbolic")
        clear_button.set_tooltip_text("Clear History")
        clear_button.connect("clicked", self._on_clear_clicked)
        header.pack_end(clear_button)
        
        # Menu button
        menu_button = Gtk.MenuButton()
        menu_button.set_icon_name("open-menu-symbolic")
        menu = Gio.Menu()
        menu.append("About", "app.about")
        menu.append("Quit", "app.quit")
        menu_button.set_menu_model(menu)
        header.pack_end(menu_button)
        
        # Main content
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        
        # Search bar
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search clipboard history...")
        self.search_entry.set_margin_start(12)
        self.search_entry.set_margin_end(12)
        self.search_entry.set_margin_top(12)
        self.search_entry.set_margin_bottom(6)
        self.search_entry.connect("search-changed", self._on_search_changed)
        content.append(self.search_entry)
        
        # Scrolled window for history list
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        
        # History list
        self.history_list = Gtk.ListBox()
        self.history_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.history_list.add_css_class("boxed-list")
        self.history_list.set_margin_start(12)
        self.history_list.set_margin_end(12)
        self.history_list.set_margin_bottom(12)
        self.history_list.connect("row-activated", self._on_row_activated)
        self.history_list.refresh = self.refresh_history
        
        scrolled.set_child(self.history_list)
        content.append(scrolled)
        
        # Assemble window
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        main_box.append(header)
        main_box.append(content)
        
        self.set_content(main_box)
        
        # Focus search on show
        self.connect("show", lambda w: self.search_entry.grab_focus())
        
        # Load initial history
        self.refresh_history()
    
    def refresh_history(self, *args):
        """Refresh the history list."""
        # Clear current list
        while True:
            row = self.history_list.get_row_at_index(0)
            if not row:
                break
            self.history_list.remove(row)
        
        # Get search query
        search = self.search_entry.get_text().strip() or None
        
        # Load entries
        entries = self.storage.get_history(limit=100, search=search)
        
        if not entries:
            # Show empty state
            label = Gtk.Label(label="No clipboard history yet")
            label.add_css_class("dim-label")
            label.set_margin_top(48)
            label.set_margin_bottom(48)
            row = Gtk.ListBoxRow()
            row.set_child(label)
            row.set_activatable(False)
            self.history_list.append(row)
        else:
            for entry in entries:
                row = ClipboardHistoryRow(entry, self.storage, self.monitor,
                                         self.secret_detector, self.enable_masking)
                self.history_list.append(row)
    
    def _on_search_changed(self, entry):
        """Handle search text change."""
        self.refresh_history()
    
    def _on_row_activated(self, list_box, row):
        """Handle row activation (copy to clipboard)."""
        if not hasattr(row, "entry"):
            return
        
        entry = row.entry
        
        if entry["type"] == "text":
            self.monitor.set_clipboard_text(entry["text"])
        else:
            self.monitor.set_clipboard_image(entry["data"])
        
        # Hide window after copying
        self.close()
    
    def _on_clear_clicked(self, button):
        """Handle clear history button click."""
        dialog = Adw.MessageDialog.new(self)
        dialog.set_heading("Clear History?")
        dialog.set_body("This will delete all clipboard history except pinned items.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("clear", "Clear")
        dialog.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_clear_response)
        dialog.present()
    
    def _on_clear_response(self, dialog, response):
        """Handle clear confirmation response."""
        if response == "clear":
            self.storage.clear_history(keep_pinned=True)
            self.refresh_history()


class ClipVaultApp(Adw.Application):
    """Main application."""
    
    def __init__(self, storage: ClipboardStorage, monitor: ClipboardMonitor,
                 secret_detector: SecretDetector):
        # TODO: Replace with final app ID (e.g., io.github.username.ClipVault)
        super().__init__(application_id="com.example.ClipVault",
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.storage = storage
        self.monitor = monitor
        self.secret_detector = secret_detector
        self.window = None
        
        # Set up actions
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", self._on_quit)
        self.add_action(quit_action)
        
        about_action = Gio.SimpleAction.new("about", None)
        about_action.connect("activate", self._on_about)
        self.add_action(about_action)
        
        show_action = Gio.SimpleAction.new("show", None)
        show_action.connect("activate", self._on_show)
        self.add_action(show_action)
    
    def do_activate(self):
        """Handle application activation."""
        if not self.window:
            self.window = ClipboardHistoryWindow(self, self.storage, self.monitor,
                                                 self.secret_detector)
        
        self.window.present()
        self.window.refresh_history()
    
    def _on_show(self, action, param):
        """Handle show action (for external activation)."""
        self.activate()
    
    def _on_quit(self, action, param):
        """Handle quit action."""
        self.quit()
    
    def _on_about(self, action, param):
        """Handle about action."""
        about = Adw.AboutWindow(
            application_name="ClipVault",
            application_icon="edit-paste-symbolic",
            developer_name="ClipVault Team",
            version="0.1.0",
            developers=["ClipVault Team"],
            copyright="© 2024 ClipVault",
            license_type=Gtk.License.MIT_X11
        )
        about.set_transient_for(self.window)
        about.present()
