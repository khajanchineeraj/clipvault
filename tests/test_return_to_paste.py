"""Regression tests: Return-to-paste focus rules in the history window."""

from __future__ import annotations

import types
import unittest
from unittest import mock

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk  # noqa: E402

from clipvault.gui import ClipboardHistoryWindow  # noqa: E402


def _fake_window(focus):
    """Minimal stand-in for the window state _on_key_pressed reads."""
    row = object()
    win = types.SimpleNamespace(
        get_focus=lambda: focus,
        history_list=mock.Mock(),
        search_entry=mock.Mock(),
        unlock_box=mock.Mock(get_visible=mock.Mock(return_value=False)),
        _on_row_activated=mock.Mock(),
    )
    win.history_list.get_selected_row.return_value = row
    return win, row


def _first_button(widget):
    """The first Gtk.Button inside ``widget`` (Adw.Banner keeps its button private)."""
    child = widget.get_first_child()
    while child is not None:
        if isinstance(child, Gtk.Button):
            return child
        found = _first_button(child)
        if found is not None:
            return found
        child = child.get_next_sibling()
    return None


def _press_return(win):
    return ClipboardHistoryWindow._on_key_pressed(win, None, Gdk.KEY_Return, 0, Gdk.ModifierType(0))


class TestReturnToPaste(unittest.TestCase):
    def test_return_pastes_selected_row_when_focus_unset(self):
        """Return with no focused widget pastes the selected history row."""
        win, row = _fake_window(focus=None)
        self.assertTrue(_press_return(win))
        win._on_row_activated.assert_called_once_with(win.history_list, row)


class TestReturnToPasteButtons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not Gtk.init_check() or Gdk.Display.get_default() is None:
            raise unittest.SkipTest("EXPLICIT: DISPLAY required to construct GTK buttons")

    def test_return_pastes_when_filter_toggle_has_focus(self):
        """A focused filter ToggleButton must not block Return-to-paste."""
        win, row = _fake_window(focus=Gtk.ToggleButton(label="Text"))
        win._whats_new_open_btn = Gtk.Button(label="What's new")
        self.assertTrue(_press_return(win))
        win._on_row_activated.assert_called_once_with(win.history_list, row)

    def test_return_left_to_focused_whats_new_button(self):
        """Return on the focused What's new button activates it, not paste."""
        btn = Gtk.Button(label="What's new")
        win, _row = _fake_window(focus=btn)
        win._whats_new_open_btn = btn
        self.assertFalse(_press_return(win))
        win._on_row_activated.assert_not_called()

    def test_return_left_to_focused_notice_dismiss_button(self):
        """Return on the notice's Dismiss button dismisses; it must not paste."""
        box = Gtk.Box()
        dismiss = Gtk.Button(label="Dismiss")
        box.append(dismiss)
        win, _row = _fake_window(focus=dismiss)
        win._whats_new_open_btn = Gtk.Button(label="What's new")
        win._whats_new_box = box
        self.assertFalse(_press_return(win))
        win._on_row_activated.assert_not_called()

    def test_return_left_to_focused_extension_banner(self):
        """Return inside the extension banner is not a paste either."""
        banner = Gtk.Box()
        btn = Gtk.Button(label="Dismiss")
        banner.append(btn)
        win, _row = _fake_window(focus=btn)
        win._ext_banner = banner
        self.assertFalse(_press_return(win))
        win._on_row_activated.assert_not_called()

    def test_return_left_to_focused_restore_banner(self):
        """Return on the settings-restored banner's OK button is not a paste."""
        banner = Adw.Banner(title="Settings restored", button_label="OK")
        ok = _first_button(banner)
        self.assertIsNotNone(ok)
        win, _row = _fake_window(focus=ok)
        win._restore_banner = banner
        self.assertFalse(_press_return(win))
        win._on_row_activated.assert_not_called()


if __name__ == "__main__":
    unittest.main()
