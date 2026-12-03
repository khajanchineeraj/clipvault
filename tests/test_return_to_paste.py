"""Regression tests: Return-to-paste focus rules in the history window."""

from __future__ import annotations

import types
import unittest
from unittest import mock

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gdk  # noqa: E402

from clipvault.gui import ClipboardHistoryWindow  # noqa: E402


def _fake_window(focus):
    """Minimal stand-in for the window state _on_key_pressed reads."""
    row = object()
    win = types.SimpleNamespace(
        get_focus=lambda: focus,
        history_list=mock.Mock(),
        search_entry=mock.Mock(),
        _on_row_activated=mock.Mock(),
    )
    win.history_list.get_selected_row.return_value = row
    return win, row


def _press_return(win):
    return ClipboardHistoryWindow._on_key_pressed(win, None, Gdk.KEY_Return, 0, Gdk.ModifierType(0))


class TestReturnToPaste(unittest.TestCase):
    def test_return_pastes_selected_row_when_focus_unset(self):
        """Return with no focused widget pastes the selected history row."""
        win, row = _fake_window(focus=None)
        self.assertTrue(_press_return(win))
        win._on_row_activated.assert_called_once_with(win.history_list, row)


if __name__ == "__main__":
    unittest.main()
