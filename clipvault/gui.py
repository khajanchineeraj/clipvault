"""GTK4/Libadwaita GUI for ClipVault."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
import logging
from datetime import datetime

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from .autoclear import AutoClearManager
from .icons import install_icon_theme, make_image, set_button_icon
from .image_preview import (
    POPOVER_PREVIEW_MAX,
    ROW_THUMB_MAX,
    load_scaled_texture,
    make_picture,
)
from .lock import DAMAGED_MESSAGE
from .secrets import (
    MASK_OVERRIDE_ALWAYS_MASK,
    MASK_OVERRIDE_ALWAYS_SHOW,
    MASK_OVERRIDE_AUTO,
    SecretDetector,
)

logger = logging.getLogger(__name__)


def _relative_time(iso_ts: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_ts)
        delta = datetime.now() - dt
        secs = int(delta.total_seconds())
        if secs < 60:
            return f"{secs}s ago"
        if secs < 3600:
            return f"{secs // 60}m ago"
        if secs < 86400:
            return f"{secs // 3600}h ago"
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return ""


class ClipboardHistoryRow(Gtk.ListBoxRow):
    """Row widget for a clipboard history entry."""

    def __init__(
        self,
        entry: dict,
        storage,
        monitor,
        secret_detector: SecretDetector,
        enable_masking: bool = True,
        memory_store=None,
        on_changed=None,
        locked: bool = False,
        show_everything: bool = False,
    ):
        super().__init__()
        self.entry = entry
        self.storage = storage
        self.monitor = monitor
        self.secret_detector = secret_detector
        self.enable_masking = enable_masking
        self.show_everything = bool(show_everything)
        self.memory_store = memory_store
        self.on_changed = on_changed
        self.revealed = False
        self.locked = locked
        self.thumb_picture = None
        self.preview_popover = None
        self._row_texture = None
        self._popover_texture = None
        self._image_full_size = (0, 0)

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(8)
        box.set_margin_bottom(8)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content_box.set_hexpand(True)

        if locked:
            label = Gtk.Label(label="••••••••  Locked")
            label.set_xalign(0)
            label.add_css_class("dim-label")
            content_box.append(label)
            box.append(content_box)
            self.set_child(box)
            self.set_activatable(False)
            return

        is_image = str(entry.get("type", "")).startswith("image")
        should_mask = False

        if entry["type"] == "text":
            text = entry.get("text", "")
            marked = entry.get("marked_sensitive", False)
            override = entry.get("mask_override", MASK_OVERRIDE_AUTO)
            should_mask = secret_detector.should_mask_in_ui(
                text,
                marked,
                enable_masking,
                mask_override=override,
                password_manager_hint=bool(entry.get("password_manager_hint")),
                show_everything=self.show_everything,
            )

            if should_mask and not self.revealed:
                preview = secret_detector.get_masked_preview(text)
            else:
                preview = text.replace("\n", " ")[:100]
                if len(text) > 100:
                    preview += "..."

            self.text_label = Gtk.Label(label=preview)
            self.text_label.set_xalign(0)
            self.text_label.set_ellipsize(Pango.EllipsizeMode.END)
            content_box.append(self.text_label)

            if should_mask:
                gesture = Gtk.GestureClick.new()
                gesture.connect("pressed", self._on_reveal_clicked)
                self.text_label.add_controller(gesture)
                self.text_label.set_tooltip_text("Click to reveal")
        elif is_image:
            self._build_image_preview(box, content_box)
            should_mask = self._image_should_mask()
        else:
            label = Gtk.Label(label=f"{entry.get('type', 'item')}")
            label.set_xalign(0)
            content_box.append(label)

        meta = _relative_time(entry.get("timestamp", ""))
        if entry.get("in_memory"):
            meta = (meta + " · memory-only").strip(" ·")
        if is_image and self._image_full_size[0] > 0:
            meta = (
                f"{self._image_full_size[0]}×{self._image_full_size[1]}"
                + (f" · {meta}" if meta else "")
            ).strip(" ·")
        time_label = Gtk.Label(label=meta)
        time_label.set_xalign(0)
        time_label.add_css_class("dim-label")
        time_label.add_css_class("caption")
        content_box.append(time_label)

        if content_box.get_parent() is None:
            box.append(content_box)

        action_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self.sens_btn = None
        if entry["type"] == "text" or is_image:
            override = entry.get("mask_override", MASK_OVERRIDE_AUTO)
            currently_hidden = bool(should_mask and not self.revealed)
            icon, tip = self._mask_button_presentation(override, currently_hidden)
            self.sens_btn = Gtk.Button()
            set_button_icon(self.sens_btn, icon)
            self.sens_btn.set_tooltip_text(tip)
            self.sens_btn.add_css_class("flat")
            self.sens_btn.connect("clicked", self._on_mask_override_clicked)
            action_box.append(self.sens_btn)

        self.pin_btn = Gtk.Button()
        set_button_icon(self.pin_btn, "pin")
        self.pin_btn.set_tooltip_text("Unpin" if entry.get("pinned") else "Pin")
        self.pin_btn.add_css_class("flat")
        if entry.get("pinned"):
            self.pin_btn.add_css_class("accent")
        self.pin_btn.connect("clicked", self._on_pin_clicked)
        action_box.append(self.pin_btn)

        self.del_btn = Gtk.Button()
        set_button_icon(self.del_btn, "trash")
        self.del_btn.set_tooltip_text("Delete")
        self.del_btn.add_css_class("flat")
        self.del_btn.connect("clicked", self._on_delete_clicked)
        action_box.append(self.del_btn)

        box.append(action_box)
        self.set_child(box)

    @staticmethod
    def _mask_button_presentation(override: str, currently_hidden: bool) -> tuple[str, str]:
        """Return (icon_role, tooltip) for the eye / mask-override button.

        Icon reflects *current* visibility for Auto-hidden items; tooltip states
        the mode and what the next click does.
        """
        if override == MASK_OVERRIDE_ALWAYS_MASK:
            return "conceal", "Always mask — click for Always show"
        if override == MASK_OVERRIDE_ALWAYS_SHOW:
            return "reveal", "Always show — click for Auto"
        if currently_hidden:
            return "conceal", "Auto-hidden — click for Always mask"
        return "reveal", "Auto (visible) — click for Always mask"

    def _image_should_mask(self) -> bool:
        """True when the thumbnail must stay hidden (masking / not revealed)."""
        if self.show_everything:
            return False
        if not self.enable_masking:
            return False
        override = self.entry.get("mask_override", MASK_OVERRIDE_AUTO)
        if override == MASK_OVERRIDE_ALWAYS_SHOW:
            return False
        if override == MASK_OVERRIDE_ALWAYS_MASK:
            return not self.revealed
        # Auto: hide when explicitly marked sensitive (images have no text heuristics)
        if self.entry.get("marked_sensitive"):
            return not self.revealed
        return False

    def _build_image_preview(self, box: Gtk.Box, content_box: Gtk.Box) -> None:
        """Attach in-memory thumbnail + label; optional larger popover on hover."""
        ctype = str(self.entry.get("type", "image"))
        data = self.entry.get("data") or b""
        masked = self._image_should_mask()

        thumb_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        thumb_box.set_valign(Gtk.Align.CENTER)

        if masked or not data:
            placeholder = Gtk.Label(label="••••")
            placeholder.add_css_class("dim-label")
            placeholder.set_size_request(ROW_THUMB_MAX, ROW_THUMB_MAX)
            placeholder.set_tooltip_text("Hidden image — click to reveal")
            gesture = Gtk.GestureClick.new()
            gesture.connect("pressed", self._on_image_reveal_clicked)
            placeholder.add_controller(gesture)
            thumb_box.append(placeholder)
            self.thumb_picture = None
            label = Gtk.Label(label="Hidden image")
            label.set_xalign(0)
            label.add_css_class("dim-label")
            content_box.append(label)
        else:
            loaded = load_scaled_texture(data, ROW_THUMB_MAX)
            if loaded is None:
                label = Gtk.Label(label=f"Image ({ctype})")
                label.set_xalign(0)
                content_box.append(label)
            else:
                self._row_texture = loaded.texture
                self._image_full_size = (loaded.full_width, loaded.full_height)
                self.thumb_picture = make_picture(
                    loaded.texture, width=loaded.width, height=loaded.height
                )
                self.thumb_picture.set_tooltip_text("Hover for larger preview · Enter to paste")
                thumb_box.append(self.thumb_picture)

                label = Gtk.Label(label="Image")
                label.set_xalign(0)
                content_box.append(label)

                # Larger preview popover (still in-memory only)
                pop_loaded = load_scaled_texture(data, POPOVER_PREVIEW_MAX)
                if pop_loaded is not None:
                    self._popover_texture = pop_loaded.texture
                    pop_pic = make_picture(
                        pop_loaded.texture, width=pop_loaded.width, height=pop_loaded.height
                    )
                    pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
                    pop_box.set_margin_start(8)
                    pop_box.set_margin_end(8)
                    pop_box.set_margin_top(8)
                    pop_box.set_margin_bottom(8)
                    pop_box.append(pop_pic)
                    dims = Gtk.Label(
                        label=f"{pop_loaded.full_width}×{pop_loaded.full_height} · in memory only"
                    )
                    dims.add_css_class("dim-label")
                    dims.add_css_class("caption")
                    pop_box.append(dims)
                    self.preview_popover = Gtk.Popover()
                    self.preview_popover.set_child(pop_box)
                    self.preview_popover.set_parent(self.thumb_picture)
                    self.preview_popover.set_autohide(True)

                    motion = Gtk.EventControllerMotion()
                    motion.connect("enter", self._on_thumb_hover_enter)
                    motion.connect("leave", self._on_thumb_hover_leave)
                    self.thumb_picture.add_controller(motion)
                    self.connect("state-flags-changed", self._on_row_state_flags)

        box.prepend(thumb_box)

    def _on_thumb_hover_enter(self, controller, x, y):
        if self.preview_popover and self.thumb_picture and not self._image_should_mask():
            self.preview_popover.popup()

    def _on_thumb_hover_leave(self, controller):
        if self.preview_popover:
            self.preview_popover.popdown()

    def _on_row_state_flags(self, widget, previous):
        # Show larger preview while the row is selected (keyboard nav)
        flags = self.get_state_flags()
        selected = bool(flags & Gtk.StateFlags.SELECTED)
        if not self.preview_popover or self._image_should_mask():
            return
        if selected:
            self.preview_popover.popup()
        else:
            self.preview_popover.popdown()

    def _on_image_reveal_clicked(self, gesture, n_press, x, y):
        self.revealed = not self.revealed
        if self.on_changed:
            # Rebuild row via refresh
            self.on_changed()

    def _on_reveal_clicked(self, gesture, n_press, x, y):
        """Temporary UI-only reveal — never mutates the store or tray export."""
        self.revealed = not self.revealed
        text = self.entry.get("text", "")
        if self.revealed:
            preview = text.replace("\n", " ")[:100] + ("..." if len(text) > 100 else "")
            self.text_label.set_label(preview)
            self.text_label.set_tooltip_text("Click to hide")
        else:
            self.text_label.set_label(self.secret_detector.get_masked_preview(text))
            self.text_label.set_tooltip_text("Click to reveal")
        # Keep eye button icon/tooltip in sync with temporary visibility.
        if getattr(self, "sens_btn", None) is not None:
            override = self.entry.get("mask_override", MASK_OVERRIDE_AUTO)
            currently_hidden = not self.revealed
            role, tip = self._mask_button_presentation(override, currently_hidden)
            set_button_icon(self.sens_btn, role)
            self.sens_btn.set_tooltip_text(tip)

    def _on_mask_override_clicked(self, button):
        # Always mutate the store (disk or memory). Never write only to the
        # throwaway dict from MemoryEntry.to_dict() — refresh rebuilds from store.
        eid = self.entry["id"]
        if self.entry.get("in_memory"):
            if not self.memory_store:
                return
            nxt = self.memory_store.cycle_mask_override(str(eid))
            # Keep local dict in sync for any pre-refresh readers
            self.entry["mask_override"] = nxt
            self.entry["marked_sensitive"] = True
            if self.on_changed:
                self.on_changed()
            return
        if isinstance(eid, int):
            nxt = self.storage.cycle_mask_override(eid)
            self.entry["mask_override"] = nxt
            if nxt == MASK_OVERRIDE_ALWAYS_MASK:
                self.entry["marked_sensitive"] = True
        if self.on_changed:
            self.on_changed()

    def _on_pin_clicked(self, button):
        if self.entry.get("in_memory"):
            # Pinning memory-only item requires explicit persist confirmation.
            # Pass id only — handler reloads from memory_store (not a stale copy).
            if self.on_changed:
                self.on_changed("pin-memory", {"id": self.entry["id"]})
            return
        eid = self.entry["id"]
        if isinstance(eid, int):
            self.storage.toggle_pin(eid)
        if self.on_changed:
            self.on_changed()

    def _on_delete_clicked(self, button):
        eid = self.entry["id"]
        if self.entry.get("in_memory") and self.memory_store:
            self.memory_store.remove(str(eid))
        elif isinstance(eid, int):
            self.storage.delete_entry(eid)
        if self.on_changed:
            self.on_changed()


class ClipboardHistoryWindow(Adw.ApplicationWindow):
    """Main popup window."""

    def __init__(
        self,
        app,
        storage,
        monitor,
        secret_detector,
        lock_mgr=None,
        memory_store=None,
        config=None,
        auto_clear=None,
        daemon=None,
    ):
        super().__init__(application=app)
        self.storage = storage
        self.monitor = monitor
        self.secret_detector = secret_detector
        self.lock_mgr = lock_mgr
        self.memory_store = memory_store
        self.config = config
        self.auto_clear = auto_clear
        self.daemon = daemon
        self.enable_masking = config.auto_mask_secrets if config else True
        self.show_everything = bool(config and config.show_everything)
        self.active_filter = "all"
        self._filter_buttons = {}

        self.set_title("ClipVault")
        self.set_default_size(520, 560)
        # Hide (don't destroy) on close so the daemon GtkApplication keeps running.
        self.set_hide_on_close(True)

        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(self.root)

        self._build_unlock_view()
        self._build_main_view()

        # CAPTURE so Esc closes even when SearchEntry would clear itself first.
        key_controller = Gtk.EventControllerKey()
        key_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_controller.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_controller)

        # Also bind Escape via ShortcutController (documented close shortcut).
        shortcut_controller = Gtk.ShortcutController()
        shortcut_controller.set_scope(Gtk.ShortcutScope.MANAGED)
        shortcut_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        shortcut_controller.add_shortcut(
            Gtk.Shortcut.new(
                Gtk.KeyvalTrigger.new(Gdk.KEY_Escape, 0),
                Gtk.CallbackAction.new(self._on_escape_action),
            )
        )
        self.add_controller(shortcut_controller)

        self.connect("map", self._on_map)
        self._update_lock_visibility()

    def _build_unlock_view(self):
        self.unlock_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.unlock_box.set_valign(Gtk.Align.CENTER)
        self.unlock_box.set_halign(Gtk.Align.CENTER)
        self.unlock_box.set_margin_start(48)
        self.unlock_box.set_margin_end(48)

        icon = make_image("lock", size=64)
        icon.set_pixel_size(64)
        self.unlock_box.append(icon)

        title = Gtk.Label(label="ClipVault is locked")
        title.add_css_class("title-1")
        self.unlock_box.append(title)

        subtitle = Gtk.Label(label="Enter your PIN or password to view clipboard history")
        subtitle.add_css_class("dim-label")
        self.unlock_box.append(subtitle)

        self.unlock_entry = Gtk.PasswordEntry()
        self.unlock_entry.set_show_peek_icon(True)
        self.unlock_entry.set_hexpand(True)
        self.unlock_entry.set_size_request(280, -1)
        self.unlock_entry.connect("activate", self._on_unlock_activate)
        self.unlock_box.append(self.unlock_entry)

        self.unlock_error = Gtk.Label(label="")
        self.unlock_error.add_css_class("error")
        self.unlock_box.append(self.unlock_error)

        self.unlock_btn = Gtk.Button(label="Unlock")
        self.unlock_btn.add_css_class("suggested-action")
        self.unlock_btn.connect("clicked", self._on_unlock_activate)
        self.unlock_box.append(self.unlock_btn)

        # Only for a damaged lock.json: no PIN can be checked, so this is the
        # way back in (CV-15, CV-20).
        self.reset_lock_btn = Gtk.Button(label="Turn lock off")
        self.reset_lock_btn.add_css_class("destructive-action")
        self.reset_lock_btn.connect("clicked", self._on_reset_damaged_lock)
        self.reset_lock_btn.set_visible(False)
        self.unlock_box.append(self.reset_lock_btn)
        self._lockout_timer = 0

        self.root.append(self.unlock_box)

    def _build_main_view(self):
        self.main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        header = Adw.HeaderBar()
        self.clear_button = Gtk.Button()
        set_button_icon(self.clear_button, "clear")
        self.clear_button.set_tooltip_text("Clear History")
        self.clear_button.connect("clicked", self._on_clear_clicked)
        header.pack_end(self.clear_button)

        self.menu_button = Gtk.MenuButton()
        set_button_icon(self.menu_button, "menu")
        menu = Gio.Menu()
        menu.append("What's new", "app.whats-new")
        menu.append("Preferences", "app.preferences")
        menu.append("About", "app.about")
        menu.append("Quit", "app.quit")
        self.menu_button.set_menu_model(menu)
        header.pack_end(self.menu_button)
        self.main_box.append(header)

        # One-time What's new notice after a version change (bundled notes only).
        # Dismiss is the banner button; a dedicated button opens the page so the
        # banner-wide click cannot also fire when dismissing.
        self._whats_new_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._whats_new_banner = Adw.Banner()
        self._whats_new_banner.set_title("ClipVault updated — see What's new")
        self._whats_new_banner.set_button_label("Dismiss")
        self._whats_new_banner.add_css_class("accent")
        self._whats_new_banner.set_revealed(False)
        self._whats_new_banner.connect("button-clicked", self._on_whats_new_banner_dismiss)
        self._whats_new_box.append(self._whats_new_banner)
        self._whats_new_open_btn = Gtk.Button(label="What's new")
        self._whats_new_open_btn.add_css_class("flat")
        self._whats_new_open_btn.set_halign(Gtk.Align.START)
        self._whats_new_open_btn.set_margin_start(12)
        self._whats_new_open_btn.set_margin_bottom(4)
        self._whats_new_open_btn.set_visible(False)
        self._whats_new_open_btn.connect("clicked", self._on_whats_new_banner_open)
        self._whats_new_box.append(self._whats_new_open_btn)
        self.main_box.append(self._whats_new_box)

        # One-time GNOME Wayland capture hint (re-login / extensions disabled)
        self._ext_banner = Adw.Banner()
        self._ext_banner.set_revealed(False)
        self._ext_banner.connect("button-clicked", self._on_ext_banner_dismiss)
        self.main_box.append(self._ext_banner)

        # Shown after a damaged settings file was replaced, until dismissed.
        self._restore_banner = Adw.Banner()
        self._restore_banner.set_button_label("OK")
        self._restore_banner.set_revealed(False)
        self._restore_banner.connect("button-clicked", self._on_restore_banner_dismiss)
        self.main_box.append(self._restore_banner)

        # Search + Incognito row
        search_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        search_row.set_margin_start(12)
        search_row.set_margin_end(12)
        search_row.set_margin_top(12)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search clipboard...")
        self.search_entry.set_hexpand(True)
        self.search_entry.connect("search-changed", lambda *_: self.refresh_history())
        search_row.append(self.search_entry)

        incognito_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        incognito_box.set_valign(Gtk.Align.CENTER)
        lock_icon = make_image("security-medium", size=16)
        incognito_box.append(lock_icon)
        self.incognito_switch = Gtk.Switch()
        self.incognito_switch.set_active(bool(self.config and self.config.incognito_mode))
        self.incognito_switch.set_valign(Gtk.Align.CENTER)
        self.incognito_switch.connect("notify::active", self._on_incognito_toggled)
        incognito_box.append(Gtk.Label(label="Incognito"))
        incognito_box.append(self.incognito_switch)
        self.incognito_remaining = Gtk.Label(label="")
        self.incognito_remaining.add_css_class("dim-label")
        self.incognito_remaining.add_css_class("caption")
        self.incognito_remaining.set_visible(False)
        incognito_box.append(self.incognito_remaining)
        search_row.append(incognito_box)
        self.main_box.append(search_row)

        # Filter chips
        filter_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        filter_box.set_margin_start(12)
        filter_box.set_margin_end(12)
        filter_box.set_margin_top(8)
        filter_box.set_margin_bottom(6)
        for label, fid in [
            ("All", "all"),
            ("Text", "text"),
            ("Images", "images"),
            ("Pinned", "pinned"),
        ]:
            btn = Gtk.ToggleButton(label=label)
            btn.set_active(fid == "all")
            btn.connect("toggled", self._on_filter_toggled, fid)
            self._filter_buttons[fid] = btn
            filter_box.append(btn)
        self.main_box.append(filter_box)

        # Auto-clear countdown hint (no content)
        self.clear_hint = Gtk.Label(label="")
        self.clear_hint.add_css_class("dim-label")
        self.clear_hint.add_css_class("caption")
        self.clear_hint.set_margin_start(12)
        self.main_box.append(self.clear_hint)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self.history_list = Gtk.ListBox()
        self.history_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.history_list.add_css_class("boxed-list")
        self.history_list.set_margin_start(12)
        self.history_list.set_margin_end(12)
        self.history_list.set_margin_bottom(6)
        self.history_list.connect("row-activated", self._on_row_activated)
        scrolled.set_child(self.history_list)
        self.main_box.append(scrolled)

        # Footer keyboard hints + privacy tagline (legible in light and dark)
        footer_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        footer_col.set_margin_start(12)
        footer_col.set_margin_end(12)
        footer_col.set_margin_bottom(12)
        footer_col.set_margin_top(4)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        for key, action in [("⏎", "Paste"), ("Ctrl+P", "Pin"), ("Del", "Remove"), ("Esc", "Close")]:
            chip = Gtk.Box(spacing=4)
            chip.add_css_class("card")
            chip.set_margin_start(2)
            k = Gtk.Label(label=key)
            k.add_css_class("caption")
            a = Gtk.Label(label=action)
            a.add_css_class("caption")
            a.add_css_class("dim-label")
            chip.append(k)
            chip.append(a)
            chip.set_margin_start(6)
            chip.set_margin_end(6)
            chip.set_margin_top(4)
            chip.set_margin_bottom(4)
            footer.append(chip)
        footer_col.append(footer)
        from . import TAGLINE

        self.tagline_label = Gtk.Label(label=TAGLINE)
        self.tagline_label.add_css_class("caption")
        self.tagline_label.add_css_class("clipvault-tagline")
        self.tagline_label.set_xalign(0)
        self.tagline_label.set_margin_start(4)
        self.tagline_label.set_tooltip_text(TAGLINE)
        footer_col.append(self.tagline_label)
        self.main_box.append(footer_col)
        # Subtle but WCAG-friendly contrast in both light and dark
        css = Gtk.CssProvider()
        css.load_from_data(
            b""".clipvault-tagline {
  color: alpha(@window_fg_color, 0.72);
  font-size: 0.85em;
  letter-spacing: 0.02em;
}"""
        )
        display = self.get_display()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        self.root.append(self.main_box)

    def _on_map(self, *_):
        self._update_lock_visibility()
        self._update_extension_banner()
        if self.lock_mgr:
            self.lock_mgr.update_activity()

    def _on_ext_banner_dismiss(self, *_args):
        self._ext_banner.set_revealed(False)
        if not self.config:
            return
        hint = {}
        if self.daemon and hasattr(self.daemon, "extension_ui_hint"):
            hint = self.daemon.extension_ui_hint() or {}
        if hint.get("blocked"):
            self.config.set("extensions_disabled_banner_dismissed_v2", True)
        else:
            self.config.set("relogin_banner_dismissed", True)

    def _update_extension_banner(self):
        """Show a one-time banner when capture needs a re-login (or extensions off)."""
        if not hasattr(self, "_ext_banner"):
            return
        hint = {}
        if self.daemon and hasattr(self.daemon, "extension_ui_hint"):
            hint = self.daemon.extension_ui_hint() or {}
        message = hint.get("message")
        if not message:
            self._ext_banner.set_revealed(False)
            return
        if hint.get("blocked"):
            if self.config and self.config.get("extensions_disabled_banner_dismissed_v2"):
                self._ext_banner.set_revealed(False)
                return
            self._ext_banner.set_title(message)
            self._ext_banner.set_button_label("Dismiss")
            self._ext_banner.set_revealed(True)
            return
        if hint.get("needs_relogin"):
            if self.config and self.config.get("relogin_banner_dismissed"):
                self._ext_banner.set_revealed(False)
                return
            self._ext_banner.set_title(message)
            self._ext_banner.set_button_label("Got it")
            self._ext_banner.set_revealed(True)
            return
        self._ext_banner.set_revealed(False)

    def _on_restore_banner_dismiss(self, *_args):
        self._restore_banner.set_revealed(False)
        if self.config:
            # Clears only the notice shown; a newer restore is shown next.
            self.config.clear_restore_notice(getattr(self, "_restore_notice_shown", None))
            self._update_restore_banner()

    def _update_restore_banner(self):
        if not hasattr(self, "_restore_banner"):
            return
        from .config import RESTORE_NOTICE_KEY, restore_notice_message

        notice = self.config.get(RESTORE_NOTICE_KEY) if self.config else None
        self._restore_notice_shown = notice
        message = restore_notice_message(notice)
        if message:
            self._restore_banner.set_title(message)
        self._restore_banner.set_revealed(bool(message))

    def _on_whats_new_banner_dismiss(self, *_args):
        from .whats_new import mark_notice_seen

        mark_notice_seen(self.config)
        if hasattr(self, "_whats_new_banner"):
            self._whats_new_banner.set_revealed(False)
        if hasattr(self, "_whats_new_open_btn"):
            self._whats_new_open_btn.set_visible(False)

    def _on_whats_new_banner_open(self, *_args):
        # Dedicated control only — never shared with Dismiss (no banner GestureClick).
        from .whats_new import mark_notice_seen

        mark_notice_seen(self.config)
        self._whats_new_banner.set_revealed(False)
        if hasattr(self, "_whats_new_open_btn"):
            self._whats_new_open_btn.set_visible(False)
        app = self.get_application()
        if app is not None:
            # Call handler directly so smoke/tests work without GApplication registration.
            app._on_whats_new(None, None)

    def _update_whats_new_banner(self):
        if not hasattr(self, "_whats_new_banner"):
            return
        from .whats_new import should_show_notice

        show = should_show_notice(self.config)
        self._whats_new_banner.set_revealed(bool(show))
        if hasattr(self, "_whats_new_open_btn"):
            self._whats_new_open_btn.set_visible(bool(show))

    def _update_lock_visibility(self):
        locked = bool(self.lock_mgr and self.lock_mgr.lock_enabled and self.lock_mgr.is_locked)
        self.unlock_box.set_visible(locked)
        self.main_box.set_visible(not locked)
        damaged = locked and getattr(self.lock_mgr, "config_damaged", False) is True
        self.reset_lock_btn.set_visible(damaged)
        self.unlock_entry.set_visible(not damaged)
        self.unlock_btn.set_visible(not damaged)
        if locked:
            self.unlock_entry.set_text("")
            self.unlock_error.set_label(DAMAGED_MESSAGE if damaged else "")
            if damaged:
                GLib.idle_add(self.reset_lock_btn.grab_focus)
            elif not self._start_lockout_countdown():
                GLib.idle_add(self.unlock_entry.grab_focus)
        else:
            self.refresh_history()
            self._update_whats_new_banner()
            self._update_restore_banner()
            GLib.idle_add(self.search_entry.grab_focus)

    def _on_unlock_activate(self, *_):
        if not self.lock_mgr:
            return
        pin = self.unlock_entry.get_text()
        ok, msg = self.lock_mgr.unlock(pin)
        if ok:
            self.unlock_error.set_label("")
            self._update_lock_visibility()
        else:
            self.unlock_error.set_label(msg)
            self.unlock_entry.select_region(0, -1)
            self._start_lockout_countdown()

    def _on_reset_damaged_lock(self, *_):
        if self.lock_mgr and self.lock_mgr.reset_damaged_lock():
            self.unlock_error.set_label("")
            self._update_lock_visibility()

    def _start_lockout_countdown(self) -> bool:
        """While a lockout runs, disable the PIN entry and count down live.

        Returns True when a lockout is active.
        """
        if not self.lock_mgr or self.lock_mgr.lockout_remaining() <= 0:
            return False
        self.unlock_entry.set_text("")
        self.unlock_entry.set_sensitive(False)
        self.unlock_btn.set_sensitive(False)
        self.unlock_error.set_label(self.lock_mgr.lockout_message())
        if not self._lockout_timer:
            self._lockout_timer = GLib.timeout_add_seconds(1, self._on_lockout_tick)
        return True

    def _on_lockout_tick(self) -> bool:
        if self.lock_mgr.lockout_remaining() > 0:
            self.unlock_error.set_label(self.lock_mgr.lockout_message())
            return GLib.SOURCE_CONTINUE
        self._lockout_timer = 0
        self.unlock_error.set_label("")
        self.unlock_entry.set_sensitive(True)
        self.unlock_btn.set_sensitive(True)
        self.unlock_entry.grab_focus()
        return GLib.SOURCE_REMOVE

    def _on_filter_toggled(self, button, fid):
        if not button.get_active():
            # Keep at least one active
            if self.active_filter == fid:
                button.set_active(True)
            return
        self.active_filter = fid
        for other_id, btn in self._filter_buttons.items():
            if other_id != fid and btn.get_active():
                btn.set_active(False)
        self.refresh_history()

    def _on_incognito_toggled(self, switch, _):
        paused = switch.get_active()
        if not paused:
            if self.daemon and hasattr(self.daemon, "disable_incognito"):
                self.daemon.disable_incognito()
            elif self.config:
                self.config.set("incognito_mode", False)
                if self.monitor:
                    self.monitor.set_paused(False)
            self.update_incognito_ui({"enabled": False, "label": ""})
            return
        # Enabling: ask for duration
        self._choose_incognito_duration()

    def _choose_incognito_duration(self):
        """Popover: 5 / 15 / 30 / 60 min or until off."""
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_start(8)
        box.set_margin_end(8)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        title = Gtk.Label(label="Pause recording for…")
        title.add_css_class("heading")
        box.append(title)

        def _pick(minutes):
            def _handler(*_a):
                pop.popdown()
                if self.daemon and hasattr(self.daemon, "enable_incognito"):
                    self.daemon.enable_incognito(minutes)
                else:
                    if self.config:
                        self.config.set("incognito_mode", True)
                        self.config.set("incognito_duration_minutes", minutes)
                    if self.monitor:
                        self.monitor.set_paused(True)
                # Keep switch on without re-entrancy
                self.incognito_switch.handler_block_by_func(self._on_incognito_toggled)
                self.incognito_switch.set_active(True)
                self.incognito_switch.handler_unblock_by_func(self._on_incognito_toggled)

            return _handler

        for label, mins in [
            ("5 minutes", 5),
            ("15 minutes", 15),
            ("30 minutes", 30),
            ("60 minutes", 60),
            ("Until I turn it off", None),
        ]:
            btn = Gtk.Button(label=label)
            btn.connect("clicked", _pick(mins))
            box.append(btn)

        def _cancel(*_a):
            pop.popdown()
            self.incognito_switch.handler_block_by_func(self._on_incognito_toggled)
            self.incognito_switch.set_active(False)
            self.incognito_switch.handler_unblock_by_func(self._on_incognito_toggled)

        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", _cancel)
        box.append(cancel)
        pop.set_child(box)
        pop.set_parent(self.incognito_switch)
        pop.popup()

    def update_incognito_ui(self, status: dict | None = None):
        """Refresh switch + remaining-time label from daemon IncognitoTimer."""
        status = status or {}
        enabled = bool(status.get("enabled", self.config and self.config.incognito_mode))
        label = status.get("label") or ""
        if self.incognito_switch.get_active() != enabled:
            self.incognito_switch.handler_block_by_func(self._on_incognito_toggled)
            self.incognito_switch.set_active(enabled)
            self.incognito_switch.handler_unblock_by_func(self._on_incognito_toggled)
        if enabled and label:
            self.incognito_remaining.set_label(label)
            self.incognito_remaining.set_visible(True)
        else:
            self.incognito_remaining.set_label("")
            self.incognito_remaining.set_visible(False)

    def update_clear_countdown(self, remaining: int):
        if remaining > 0:
            self.clear_hint.set_label(f"Clearing sensitive clipboard in {remaining}s")
        else:
            self.clear_hint.set_label("")

    def refresh_history(self, *args):
        if self.lock_mgr and self.lock_mgr.lock_enabled and self.lock_mgr.is_locked:
            return
        if self.config:
            self.config.load()
            # A reload can restore damaged settings: say so right away.
            self._update_restore_banner()

        while True:
            row = self.history_list.get_row_at_index(0)
            if not row:
                break
            self.history_list.remove(row)

        search = self.search_entry.get_text().strip() or None

        # Merge memory-only + disk history
        entries = []
        if self.memory_store:
            entries.extend(self.memory_store.get_all())
        entries.extend(self.storage.get_history(limit=100, search=search))

        # Apply filter
        filtered = []
        for e in entries:
            if (
                search
                and e.get("type") == "text"
                and search.lower() not in (e.get("text") or "").lower()
            ):
                if not e.get("in_memory"):
                    pass  # disk search already filtered
                else:
                    continue
            if self.active_filter == "text" and e.get("type") != "text":
                continue
            if self.active_filter == "images" and not str(e.get("type", "")).startswith("image"):
                continue
            if self.active_filter == "pinned" and not e.get("pinned"):
                continue
            filtered.append(e)

        if not filtered:
            if self.config and self.config.incognito_mode:
                msg = "Incognito is on — new copies are not recorded"
            elif self.active_filter != "all":
                msg = "No items match this filter"
            else:
                msg = "No clipboard history yet"
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            empty.set_margin_top(48)
            empty.set_margin_bottom(48)
            icon = make_image("app", size=48)
            icon.set_pixel_size(48)
            icon.add_css_class("dim-label")
            empty.append(icon)
            label = Gtk.Label(label=msg)
            label.add_css_class("dim-label")
            empty.append(label)
            if self.config and self.config.incognito_mode:
                hint = Gtk.Label(label="Turn off Incognito to resume capturing")
                hint.add_css_class("caption")
                hint.add_css_class("dim-label")
                empty.append(hint)
            row = Gtk.ListBoxRow()
            row.set_child(empty)
            row.set_activatable(False)
            self.history_list.append(row)
            return

        self.enable_masking = self.config.auto_mask_secrets if self.config else True
        self.show_everything = bool(self.config and self.config.show_everything)
        for entry in filtered:
            row = ClipboardHistoryRow(
                entry,
                self.storage,
                self.monitor,
                self.secret_detector,
                self.enable_masking,
                self.memory_store,
                self._on_row_changed,
                show_everything=self.show_everything,
            )
            self.history_list.append(row)

    def _on_row_changed(self, action=None, entry=None):
        if action == "pin-memory" and entry:
            self._confirm_persist_sensitive(entry)
            return
        self.refresh_history()
        # Remask / delete / pin must replace the tray D-Bus snapshot immediately
        # so session readers never keep a stale unmasked preview.
        app = self.get_application()
        if app is not None and hasattr(app, "refresh_tray_recent"):
            app.refresh_tray_recent()

    def _confirm_persist_sensitive(self, entry):
        # Resolve from the live store by id — never trust a stale to_dict() copy.
        entry_id = str((entry or {}).get("id") or "")
        dialog = Adw.MessageDialog.new(self)
        dialog.set_heading("Pin sensitive item?")
        dialog.set_body(
            "This item is memory-only and will be lost on restart. "
            "Pinning will encrypt and save it to disk. Continue?"
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("pin", "Pin & Save")
        dialog.set_response_appearance("pin", Adw.ResponseAppearance.SUGGESTED)

        def on_resp(d, response):
            if response == "pin" and self.memory_store and entry_id:
                live = self.memory_store.get(entry_id)
                if not live:
                    self.refresh_history()
                    return
                popped = self.memory_store.pop_for_persist(entry_id)
                if popped and popped.text is not None:
                    self.storage.add_text(popped.text, marked_sensitive=True)
                    # Pin the newly added entry
                    hist = self.storage.get_history(limit=1)
                    if hist:
                        self.storage.toggle_pin(hist[0]["id"])
                    popped.wipe()
                self.refresh_history()

        dialog.connect("response", on_resp)
        dialog.present()

    def _on_row_activated(self, list_box, row):
        if not hasattr(row, "entry"):
            return
        entry = row.entry
        if entry["type"] == "text":
            text = entry["text"]
            self.monitor.set_clipboard_text(text)
            # Auto-clear if sensitive
            marked = entry.get("marked_sensitive") or entry.get("in_memory")
            is_sens, _ = self.secret_detector.is_sensitive(text)
            if (marked or is_sens) and self.daemon:
                self.daemon.schedule_auto_clear_for_text(text)
            elif (marked or is_sens) and self.auto_clear:
                self.auto_clear.schedule(AutoClearManager.hash_text(text))
        else:
            self.monitor.set_clipboard_image(entry["data"])
        if self.lock_mgr:
            self.lock_mgr.update_activity()
        self.set_visible(False)

    def _on_clear_clicked(self, button):
        dialog = Adw.MessageDialog.new(self)
        dialog.set_heading("Clear History?")
        dialog.set_body("Deletes all history except pinned items. Memory-only items are wiped too.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("clear", "Clear")
        dialog.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d, response):
            if response == "clear":
                self.storage.clear_history(keep_pinned=True)
                if self.memory_store:
                    self.memory_store.clear()
                self.refresh_history()

        dialog.connect("response", on_resp)
        dialog.present()

    def _hide_popup(self) -> None:
        """Hide the history window; daemon GtkApplication keeps running."""
        self.set_visible(False)

    def _on_escape_action(self, widget, args):
        self._hide_popup()
        return True

    def _on_key_pressed(self, controller, keyval, keycode, state):
        # Esc hides the popup (daemon keeps running)
        if keyval == Gdk.KEY_Escape:
            self._hide_popup()
            return True
        # Locked: the history shortcuts below must not steal keys (Backspace,
        # Delete, Return) from the unlock entry (CV-15).
        if self.unlock_box.get_visible():
            return False
        # Ctrl+P pin selected
        if keyval in (Gdk.KEY_p, Gdk.KEY_P) and (state & Gdk.ModifierType.CONTROL_MASK):
            row = self.history_list.get_selected_row()
            if row and hasattr(row, "_on_pin_clicked"):
                row._on_pin_clicked(None)
            return True
        # Backspace edits a focused text field (the search box); it removes the
        # selected clip only when no text field has focus (CV-15).
        if keyval == Gdk.KEY_BackSpace and isinstance(self.get_focus(), Gtk.Editable):
            return False
        # Delete
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete, Gdk.KEY_BackSpace):
            row = self.history_list.get_selected_row()
            if row and hasattr(row, "_on_delete_clicked"):
                row._on_delete_clicked(None)
            return True
        # Enter paste — do not steal Return from notice buttons (What's new,
        # its Dismiss, the extension and restore banners); they handle Return themselves.
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            focus = self.get_focus()
            if focus is not None:
                wn = getattr(self, "_whats_new_open_btn", None)
                areas = [
                    getattr(self, n, None)
                    for n in ("_whats_new_box", "_ext_banner", "_restore_banner")
                ]
                if focus is wn or any(
                    a is not None and (focus is a or focus.is_ancestor(a)) for a in areas
                ):
                    return False
            hist = getattr(self, "history_list", None)
            row = self.history_list.get_selected_row() if hist is not None else None
            if row:
                self._on_row_activated(self.history_list, row)
            return True
        return False


class ClipVaultApp(Adw.Application):
    """Main application."""

    def __init__(
        self,
        storage,
        monitor,
        secret_detector,
        lock_mgr=None,
        memory_store=None,
        config=None,
        auto_clear=None,
        daemon=None,
    ):
        from . import APP_ID

        super().__init__(
            application_id=APP_ID,
            # DEFAULT_FLAGS includes UNIQUE (single-instance on the session bus).
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS | Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.storage = storage
        self.monitor = monitor
        self.secret_detector = secret_detector
        self.lock_mgr = lock_mgr
        self.memory_store = memory_store
        self.config = config
        self.auto_clear = auto_clear
        self.daemon = daemon
        self.window = None
        self.prefs_window = None

        for name, handler in [
            ("quit", self._on_quit),
            ("about", self._on_about),
            ("whats-new", self._on_whats_new),
            ("show", self._on_show),
            ("toggle", self._on_toggle),
            ("preferences", self._on_preferences),
            ("clear-history", self._on_clear_history),
            ("panic", self._on_panic),
            ("toggle-incognito", self._on_toggle_incognito),
        ]:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", handler)
            self.add_action(action)

        # GNOME Shell extension pushes clipboard content via these actions.
        capture_text = Gio.SimpleAction.new("capture-text", GLib.VariantType.new("s"))
        capture_text.connect("activate", self._on_capture_text)
        self.add_action(capture_text)
        capture_secret = Gio.SimpleAction.new("capture-text-secret", GLib.VariantType.new("s"))
        capture_secret.connect("activate", self._on_capture_text_secret)
        self.add_action(capture_secret)
        capture_image = Gio.SimpleAction.new("capture-image", GLib.VariantType.new("s"))
        capture_image.connect("activate", self._on_capture_image)
        self.add_action(capture_image)
        # Stateful action so the tray helper can Describe() remaining time.
        self._incognito_info = Gio.SimpleAction.new_stateful(
            "incognito-info", None, GLib.Variant.new_string("")
        )
        self.add_action(self._incognito_info)
        # Tray recent clipboard snapshot (JSON) + paste-by-ref.
        self._tray_recent = Gio.SimpleAction.new_stateful(
            "tray-recent", None, GLib.Variant.new_string("{}")
        )
        self.add_action(self._tray_recent)
        paste_recent = Gio.SimpleAction.new("paste-recent", GLib.VariantType.new("s"))
        paste_recent.connect("activate", self._on_paste_recent)
        self.add_action(paste_recent)
        GLib.idle_add(self.refresh_tray_recent)
        # Every lock-state change rebuilds the tray snapshot, so a lock hides
        # the recent clips and an unlock shows them again (CV-25).
        if self.lock_mgr is not None:
            self.lock_mgr.add_listener(lambda: GLib.idle_add(self.refresh_tray_recent))

    def do_activate(self):
        try:
            install_icon_theme()
        except Exception as e:
            logger.warning("Icon theme setup failed during activate: %s", e)
        self._ensure_window()
        if self.lock_mgr:
            self.lock_mgr.check_auto_lock()
        self.window._update_lock_visibility()
        self.window.present()
        if self.lock_mgr:
            self.lock_mgr.update_activity()

    def do_command_line(self, command_line):
        # Headless for ``clipvault start`` / systemd. D-Bus Activate still
        # invokes do_activate (org.freedesktop.Application) separately.
        # If argv requests show (rare), present the window.
        try:
            argv = list(command_line.get_arguments() or [])
        except Exception:
            argv = []
        if any(a in ("--show", "show", "launch") for a in argv[1:]):
            self.activate()
        return 0

    def _ensure_window(self):
        if not self.window:
            self.window = ClipboardHistoryWindow(
                self,
                self.storage,
                self.monitor,
                self.secret_detector,
                self.lock_mgr,
                self.memory_store,
                self.config,
                self.auto_clear,
                self.daemon,
            )

    def _on_show(self, action, param):
        self.activate()

    def _on_toggle(self, action, param):
        self._ensure_window()
        if self.window.is_visible():
            self.window.set_visible(False)
        else:
            self.activate()

    def _on_quit(self, action, param):
        self.quit()

    def _on_whats_new(self, action, param):
        from .whats_new import mark_notice_seen
        from .whats_new_window import WhatsNewWindow

        self._ensure_window()
        # Opening the page (menu or banner button) marks the notice seen and hides the banner.
        mark_notice_seen(self.config)
        if self.window is not None:
            if hasattr(self.window, "_whats_new_banner"):
                self.window._whats_new_banner.set_revealed(False)
            if hasattr(self.window, "_whats_new_open_btn"):
                self.window._whats_new_open_btn.set_visible(False)
        win = WhatsNewWindow(parent=self.window)
        win.present()

    def _on_about(self, action, param):
        import html as html_mod

        from . import PROJECT_URL, TAGLINE, __version__
        from .whats_new import load_whats_new_markdown

        about = Adw.AboutWindow(
            application_name="ClipVault",
            application_icon="io.github.khajanchineeraj.ClipVault",
            developer_name="ClipVault Contributors",
            version=__version__,
            comments=TAGLINE,
            developers=["ClipVault Contributors"],
            copyright="© 2024–2026 ClipVault Contributors",
            license_type=Gtk.License.GPL_3_0,
            website=PROJECT_URL,
            issue_url=f"{PROJECT_URL}/issues",
        )
        # Bundled release notes only (never fetched). Adw expects a small HTML blob.
        md = load_whats_new_markdown()
        notes_html = "<p>" + html_mod.escape(TAGLINE) + "</p>"
        for line in md.splitlines():
            if line.startswith("- "):
                notes_html += f"<p>• {html_mod.escape(line[2:])}</p>"
        about.set_release_notes_version(__version__)
        about.set_release_notes(notes_html)
        if self.window:
            about.set_transient_for(self.window)
        about.present()

    def refresh_tray_recent(self) -> bool:
        """Update the tray-recent action state for the helper menu."""
        try:
            if self.config:
                self.config.load()
                if self.window:
                    # A reload can restore damaged settings: an open window says so.
                    self.window._update_restore_banner()
            from .tray_recent import build_tray_recent_payload, dumps_tray_recent

            payload = build_tray_recent_payload(
                storage=self.storage,
                memory_store=self.memory_store,
                secret_detector=self.secret_detector,
                config=self.config,
                lock_mgr=self.lock_mgr,
            )
            self._tray_recent.set_state(GLib.Variant.new_string(dumps_tray_recent(payload)))
        except Exception as e:
            logger.warning("refresh_tray_recent failed: %s", e)
        return False

    def _on_paste_recent(self, action, param):
        """Paste a history item by tray ref (d:<id> or m:<id>)."""
        if param is None:
            return
        ref = param.get_string()
        if not ref:
            return
        from .tray_recent import paste_allowed

        if not paste_allowed(self.lock_mgr):
            # Locked: show the unlock screen instead of pasting (CV-25).
            self._ensure_window()
            self.window._update_lock_visibility()
            self.window.present()
            return
        entry = None
        if ref.startswith("m:") and self.memory_store:
            mid = ref[2:]
            for e in self.memory_store.get_all():
                if str(e.get("id")) == mid:
                    entry = e
                    break
        elif ref.startswith("d:"):
            try:
                eid = int(ref[2:])
            except ValueError:
                return
            entry = self.storage.get_entry(eid)
        if not entry:
            return
        if entry.get("type") == "text":
            text = entry.get("text") or ""
            self.monitor.set_clipboard_text(text)
            marked = entry.get("marked_sensitive") or entry.get("in_memory")
            is_sens, _ = self.secret_detector.is_sensitive(text)
            if (marked or is_sens) and self.daemon:
                self.daemon.schedule_auto_clear_for_text(text)
        elif str(entry.get("type", "")).startswith("image"):
            data = entry.get("data") or b""
            if data:
                self.monitor.set_clipboard_image(data)
        if self.lock_mgr:
            self.lock_mgr.update_activity()

    def _on_preferences(self, action, param):
        from .preferences import PreferencesWindow

        # Locked: show the unlock screen instead, so the lock cannot be
        # switched off or weakened without the PIN (CV-20).
        if self.lock_mgr:
            self.lock_mgr.check_auto_lock()
            if self.lock_mgr.lock_enabled and self.lock_mgr.is_locked:
                self._ensure_window()
                self.window._update_lock_visibility()
                self.window.present()
                return

        stats = self.storage.get_stats()
        self.prefs_window = PreferencesWindow(
            self.window,
            self.config,
            stats,
            lock_mgr=self.lock_mgr,
            daemon=self.daemon,
        )
        self.prefs_window.present()

    def _on_clear_history(self, action, param):
        self.storage.clear_history(keep_pinned=True)
        if self.memory_store:
            self.memory_store.clear()
        if self.window:
            self.window.refresh_history()

    def _on_toggle_incognito(self, action, param):
        if not self.daemon:
            return
        if self.daemon.incognito.enabled:
            self.daemon.disable_incognito()
        else:
            # Tray uses last chosen duration (None = until off)
            self.daemon.enable_incognito(
                self.config.incognito_duration_minutes if self.config else None
            )

    def set_incognito_info_state(self, label: str) -> None:
        if hasattr(self, "_incognito_info"):
            self._incognito_info.set_state(GLib.Variant.new_string(label or ""))

    def _on_capture_text(self, action, param):
        """Receive text from the GNOME Shell extension (or tests)."""
        self._ingest_captured_text(param, password_manager_hint=False)

    def _on_capture_text_secret(self, action, param):
        """Receive password-manager clipboard text (PM MIME hint present)."""
        self._ingest_captured_text(param, password_manager_hint=True)

    def _ingest_captured_text(self, param, *, password_manager_hint: bool):
        if param is None:
            return
        text = param.get_string()
        if not text:
            return
        mon = getattr(self.daemon, "monitor", None) if self.daemon else None
        if mon is not None and hasattr(mon, "ingest_text"):
            mon.ingest_text(text, password_manager_hint=password_manager_hint)
        elif self.daemon is not None:
            self.daemon._on_text_captured(text, password_manager_hint=password_manager_hint)

    def _on_capture_image(self, action, param):
        """Receive base64 image from the GNOME Shell extension (or tests)."""
        if param is None:
            return
        b64 = param.get_string()
        if not b64:
            return
        mon = getattr(self.daemon, "monitor", None) if self.daemon else None
        if mon is not None and hasattr(mon, "ingest_image_b64"):
            mon.ingest_image_b64(b64)
        elif self.daemon is not None:
            import base64

            try:
                data = base64.b64decode(b64)
            except Exception:
                return
            self.daemon._on_image_captured(data, "png")

    def _on_panic(self, action, param):
        dialog = Adw.MessageDialog.new(self.window)
        dialog.set_heading("Panic Wipe?")
        dialog.set_body(
            "This permanently destroys all history, memory-only items, "
            "and the encryption key. This cannot be undone."
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("wipe", "Wipe Everything")
        dialog.set_response_appearance("wipe", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d, response):
            if response == "wipe" and self.daemon:
                self.daemon.panic_wipe()
                if self.window:
                    self.window.refresh_history()

        dialog.connect("response", on_resp)
        dialog.present()
