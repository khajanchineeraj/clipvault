"""What's new window — content from the offline bundled markdown only."""

from __future__ import annotations

from gi.repository import Adw, Gtk, Pango

from . import TAGLINE, __version__
from .whats_new import load_whats_new_markdown, markdown_to_pango_markup


class WhatsNewWindow(Adw.Window):
    """Always-available What's new page (dark-mode friendly Adw chrome)."""

    def __init__(self, parent=None):
        super().__init__()
        self.set_title(f"What's new — ClipVault {__version__}")
        self.set_default_size(520, 560)
        if parent is not None:
            self.set_transient_for(parent)
            self.set_modal(True)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(24)
        box.set_margin_start(20)
        box.set_margin_end(20)

        tag = Gtk.Label(label=TAGLINE)
        tag.add_css_class("dim-label")
        tag.set_wrap(True)
        tag.set_xalign(0)
        box.append(tag)

        body = Gtk.Label()
        body.set_wrap(True)
        body.set_xalign(0)
        body.set_selectable(True)
        body.set_use_markup(True)
        body.set_markup(markdown_to_pango_markup(load_whats_new_markdown()))
        body.set_ellipsize(Pango.EllipsizeMode.NONE)
        box.append(body)

        note = Gtk.Label(label="These notes are bundled with the app and are never downloaded.")
        note.add_css_class("caption")
        note.add_css_class("dim-label")
        note.set_wrap(True)
        note.set_xalign(0)
        box.append(note)

        scroller.set_child(box)
        toolbar.set_content(scroller)
        self.set_content(toolbar)
