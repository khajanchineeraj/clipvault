"""Preferences window for ClipboardX."""

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, Gio
import logging
from .config import Config

logger = logging.getLogger(__name__)


class PreferencesWindow(Adw.PreferencesWindow):
    """Preferences window with sidebar navigation."""
    
    def __init__(self, parent, config: Config, storage_stats: dict):
        """Initialize preferences window.
        
        Args:
            parent: Parent window
            config: Configuration object
            storage_stats: Storage statistics
        """
        super().__init__()
        self.config = config
        self.storage_stats = storage_stats
        
        self.set_title("ClipboardX Preferences")
        self.set_default_size(700, 600)
        self.set_transient_for(parent)
        self.set_modal(True)
        
        # Add pages
        self._add_privacy_page()
        self._add_general_page()
        self._add_security_page()
        self._add_shortcuts_page()
        self._add_about_page()
    
    def _add_privacy_page(self):
        """Add privacy preferences page."""
        page = Adw.PreferencesPage()
        page.set_title("Privacy")
        page.set_icon_name("security-medium-symbolic")
        
        # General privacy group
        general_group = Adw.PreferencesGroup()
        general_group.set_title("General privacy")
        general_group.set_description("Manage how clipboard data is handled.")
        
        # Auto-mask passwords and secrets
        mask_row = Adw.SwitchRow()
        mask_row.set_title("Auto-mask passwords and secrets")
        mask_row.set_subtitle("Hide passwords and secrets in clipboard previews")
        mask_row.set_active(self.config.auto_mask_secrets)
        mask_row.connect("notify::active", self._on_auto_mask_changed)
        general_group.add(mask_row)
        
        # Skip password manager copies
        skip_pm_row = Adw.SwitchRow()
        skip_pm_row.set_title("Skip password manager copies")
        skip_pm_row.set_subtitle("Don't save copies from password managers")
        skip_pm_row.set_active(self.config.skip_password_managers)
        skip_pm_row.connect("notify::active", self._on_skip_pm_changed)
        general_group.add(skip_pm_row)
        
        # Incognito mode
        incognito_row = Adw.SwitchRow()
        incognito_row.set_title("Incognito mode")
        incognito_row.set_subtitle("Don't record clipboard history while enabled")
        incognito_row.set_active(self.config.incognito_mode)
        incognito_row.connect("notify::active", self._on_incognito_changed)
        general_group.add(incognito_row)
        
        # Auto-delete items after
        auto_delete_row = Adw.ComboRow()
        auto_delete_row.set_title("Auto-delete items after")
        auto_delete_row.set_subtitle("Old clipboard items will be removed automatically")
        
        delete_model = Gtk.StringList()
        delete_options = [
            ("Never", None),
            ("1 day", 1),
            ("7 days", 7),
            ("30 days", 30),
            ("90 days", 90),
        ]
        for label, _ in delete_options:
            delete_model.append(label)
        
        auto_delete_row.set_model(delete_model)
        
        # Set current selection
        current_days = self.config.auto_expire_days
        selected_idx = 0
        for idx, (_, days) in enumerate(delete_options):
            if days == current_days:
                selected_idx = idx
                break
        auto_delete_row.set_selected(selected_idx)
        
        auto_delete_row.connect("notify::selected", 
                               lambda row, _: self._on_auto_delete_changed(row, delete_options))
        general_group.add(auto_delete_row)
        
        page.add(general_group)
        
        # Ignored apps group
        ignored_group = Adw.PreferencesGroup()
        ignored_group.set_title("Ignored apps")
        ignored_group.set_description("Clipboard data from these apps will not be saved.")
        
        # List ignored apps
        for app_name in self.config.ignored_apps:
            app_row = Adw.ActionRow()
            app_row.set_title(app_name)
            
            ignored_label = Gtk.Label(label="Ignored")
            ignored_label.add_css_class("dim-label")
            app_row.add_suffix(ignored_label)
            
            ignored_group.add(app_row)
        
        # Add button
        add_button_row = Adw.ActionRow()
        add_button = Gtk.Button()
        add_button.set_icon_name("list-add-symbolic")
        add_button.set_valign(Gtk.Align.CENTER)
        add_button.add_css_class("flat")
        add_button.connect("clicked", self._on_add_ignored_app)
        add_button_row.add_suffix(add_button)
        add_button_row.set_title("Add...")
        ignored_group.add(add_button_row)
        
        page.add(ignored_group)
        self.add(page)
    
    def _add_general_page(self):
        """Add general preferences page."""
        page = Adw.PreferencesPage()
        page.set_title("General")
        page.set_icon_name("preferences-other-symbolic")
        
        # History group
        history_group = Adw.PreferencesGroup()
        history_group.set_title("History")
        
        # Max history size
        max_history_row = Adw.SpinRow.new_with_range(100, 10000, 100)
        max_history_row.set_title("Maximum history entries")
        max_history_row.set_subtitle("Number of clipboard items to keep")
        max_history_row.set_value(self.config.max_history)
        max_history_row.connect("notify::value", self._on_max_history_changed)
        history_group.add(max_history_row)
        
        # Statistics
        stats_row = Adw.ActionRow()
        stats_row.set_title("Current statistics")
        stats_text = f"{self.storage_stats.get('total', 0)} total · "
        stats_text += f"{self.storage_stats.get('text', 0)} text · "
        stats_text += f"{self.storage_stats.get('images', 0)} images · "
        stats_text += f"{self.storage_stats.get('pinned', 0)} pinned"
        stats_row.set_subtitle(stats_text)
        history_group.add(stats_row)
        
        page.add(history_group)
        self.add(page)
    
    def _add_security_page(self):
        """Add security preferences page."""
        page = Adw.PreferencesPage()
        page.set_title("Security")
        page.set_icon_name("security-high-symbolic")
        
        # Security group
        security_group = Adw.PreferencesGroup()
        security_group.set_title("Protect your clipboard history")
        
        # Encryption status
        encrypt_row = Adw.ActionRow()
        encrypt_row.set_title("Encrypt history (keyring key)")
        encrypt_row.set_subtitle("Clipboard history is encrypted with your keyring key")
        
        lock_icon = Gtk.Image.new_from_icon_name("security-high-symbolic")
        encrypt_row.add_prefix(lock_icon)
        
        enabled_label = Gtk.Label(label="✓ Enabled")
        enabled_label.add_css_class("success")
        encrypt_row.add_suffix(enabled_label)
        
        security_group.add(encrypt_row)
        
        # Network access
        network_row = Adw.ActionRow()
        network_row.set_title("Network access: Blocked")
        network_row.set_subtitle("No internet connection, telemetry, or remote resources")
        
        network_icon = Gtk.Image.new_from_icon_name("network-offline-symbolic")
        network_row.add_prefix(network_icon)
        
        blocked_badge = Gtk.Label(label="Blocked")
        blocked_badge.add_css_class("error")
        network_row.add_suffix(blocked_badge)
        
        security_group.add(network_row)
        
        # Secure clear
        clear_row = Adw.ActionRow()
        clear_row.set_title("Securely clear all history")
        clear_row.set_subtitle("Permanently delete all clipboard history")
        
        clear_button = Gtk.Button(label="Clear History")
        clear_button.set_valign(Gtk.Align.CENTER)
        clear_button.add_css_class("destructive-action")
        clear_button.connect("clicked", self._on_secure_clear)
        clear_row.add_suffix(clear_button)
        
        security_group.add(clear_row)
        
        page.add(security_group)
        self.add(page)
    
    def _add_shortcuts_page(self):
        """Add keyboard shortcuts page."""
        page = Adw.PreferencesPage()
        page.set_title("Shortcuts")
        page.set_icon_name("input-keyboard-symbolic")
        
        shortcuts_group = Adw.PreferencesGroup()
        shortcuts_group.set_title("Keyboard shortcuts")
        shortcuts_group.set_description("Configure keyboard shortcuts in GNOME Settings → Keyboard → Custom Shortcuts")
        
        # Show window shortcut
        shortcut_row = Adw.ActionRow()
        shortcut_row.set_title("Show clipboard history")
        shortcut_row.set_subtitle(f"Suggested: {self.config.keyboard_shortcut}")
        
        command_label = Gtk.Label(label="clipboardx show")
        command_label.add_css_class("monospace")
        command_label.set_selectable(True)
        shortcut_row.add_suffix(command_label)
        
        shortcuts_group.add(shortcut_row)
        
        # Help text
        help_row = Adw.ActionRow()
        help_row.set_title("How to set up")
        help_row.set_subtitle("Open Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts, then add a new shortcut with the command above")
        shortcuts_group.add(help_row)
        
        page.add(shortcuts_group)
        self.add(page)
    
    def _add_about_page(self):
        """Add about page."""
        page = Adw.PreferencesPage()
        page.set_title("About")
        page.set_icon_name("help-about-symbolic")
        
        about_group = Adw.PreferencesGroup()
        
        # App info
        app_row = Adw.ActionRow()
        app_row.set_title("ClipboardX")
        app_row.set_subtitle("Version 0.1.0")
        about_group.add(app_row)
        
        # Core principles
        principles_row = Adw.ActionRow()
        principles_row.set_title("Core Principles")
        principles_row.set_subtitle("🔒 Encrypted · 🌐 Offline · 🚫 No AI · 🔓 Open Source")
        about_group.add(principles_row)
        
        # Description
        desc_row = Adw.ActionRow()
        desc_row.set_title("Modern clipboard history manager for Ubuntu/GNOME")
        about_group.add(desc_row)
        
        # License
        license_row = Adw.ActionRow()
        license_row.set_title("License")
        license_row.set_subtitle("GPL-3.0-or-later")
        about_group.add(license_row)
        
        page.add(about_group)
        self.add(page)
    
    # Callbacks
    def _on_auto_mask_changed(self, row, _):
        """Handle auto-mask toggle."""
        self.config.set("auto_mask_secrets", row.get_active())
    
    def _on_skip_pm_changed(self, row, _):
        """Handle skip password manager toggle."""
        self.config.set("skip_password_managers", row.get_active())
    
    def _on_incognito_changed(self, row, _):
        """Handle incognito mode toggle."""
        self.config.set("incognito_mode", row.get_active())
    
    def _on_auto_delete_changed(self, row, options):
        """Handle auto-delete selection."""
        selected = row.get_selected()
        _, days = options[selected]
        self.config.set("auto_expire_days", days)
    
    def _on_max_history_changed(self, row, _):
        """Handle max history change."""
        self.config.set("max_history", int(row.get_value()))
    
    def _on_add_ignored_app(self, button):
        """Handle add ignored app."""
        # TODO: Show dialog to add app
        logger.info("Add ignored app clicked")
    
    def _on_secure_clear(self, button):
        """Handle secure clear."""
        # TODO: Show confirmation and clear
        logger.info("Secure clear clicked")
