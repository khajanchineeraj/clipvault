"""GNOME custom keyboard shortcut management via gsettings."""

import contextlib
import logging
import subprocess

logger = logging.getLogger(__name__)

SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM_KEY = "custom-keybindings"
CUSTOM_PATH_PREFIX = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
CUSTOM_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"

# ClipVault binding identity
CLIPVAULT_NAME = "ClipVault"
CLIPVAULT_COMMAND = "clipvault show"
DEFAULT_BINDING = "<Control><Alt>v"  # Avoid Super+V (notification tray)
SUPER_V = "<Super>v"


class ShortcutManager:
    """Manage GNOME custom keybindings without clobbering existing ones."""

    def __init__(self, run_cmd=None):
        """Initialize shortcut manager.

        Args:
            run_cmd: Optional injectable for tests (signature like subprocess.run)
        """
        self._run = run_cmd or subprocess.run

    def list_custom_paths(self) -> list[str]:
        """Return current custom-keybindings path list."""
        raw = self._gsettings_get(SCHEMA, CUSTOM_KEY)
        return parse_gsettings_list(raw)

    def find_clipvault_binding(self) -> tuple[str, str] | None:
        """Find existing ClipVault custom binding.

        Returns:
            (path, accelerator) or None
        """
        for path in self.list_custom_paths():
            try:
                name = self._gsettings_get_rel(CUSTOM_SCHEMA, path, "name")
                if name.strip("'\"") == CLIPVAULT_NAME:
                    binding = self._gsettings_get_rel(CUSTOM_SCHEMA, path, "binding")
                    return path, binding.strip("'\"")
            except Exception:
                continue
        return None

    def is_super_v_bound_to_tray(self) -> bool:
        """Detect if Super+V is bound to GNOME message tray / notifications."""
        # Common GNOME schemas for Super+V
        checks = [
            ("org.gnome.shell.keybindings", "toggle-message-tray"),
            ("org.gnome.shell.keybindings", "toggle-overview"),
        ]
        for schema, key in checks:
            try:
                val = self._gsettings_get(schema, key)
                if SUPER_V.lower() in val.lower() or "<Super>v" in val:
                    return True
            except Exception:
                continue
        return True  # Assume conflict on Ubuntu/GNOME by default

    def install(
        self,
        binding: str | None = None,
        move_super_v: bool = False,
    ) -> dict:
        """Install ClipVault custom keybinding.

        Args:
            binding: Accelerator string (e.g. '<Control><Alt>v')
            move_super_v: If True and Super+V requested, clear tray binding first

        Returns:
            dict with path, binding, and any notes
        """
        from .sandbox import detect_sandbox

        sandbox = detect_sandbox()
        if not sandbox.can_write_gsettings_shortcuts:
            note = (
                f"Running under {sandbox.kind}: cannot write GNOME custom keybindings. "
                "Bind Ctrl+Alt+V (or another chord) manually in Settings → Keyboard, "
                "or use a portal-capable desktop with GlobalShortcuts when available."
            )
            logger.info(note)
            return {
                "path": None,
                "binding": binding or DEFAULT_BINDING,
                "notes": [note],
                "skipped": True,
            }

        if binding is None:
            binding = DEFAULT_BINDING if self.is_super_v_bound_to_tray() else SUPER_V

        notes = []
        if binding == SUPER_V and self.is_super_v_bound_to_tray():
            if move_super_v:
                self._clear_super_v_from_tray()
                notes.append("Moved Super+V off message tray")
            else:
                binding = DEFAULT_BINDING
                notes.append("Super+V conflicts with message tray; using Ctrl+Alt+V")

        existing = self.find_clipvault_binding()
        if existing:
            path, _ = existing
            self._set_binding(path, binding)
            notes.append("Updated existing ClipVault binding")
            return {"path": path, "binding": binding, "notes": notes}

        # Allocate a free custom path
        paths = self.list_custom_paths()
        path = allocate_custom_path(paths)
        new_paths = paths + [path]

        # Set the list first, then the individual binding
        self._gsettings_set_list(SCHEMA, CUSTOM_KEY, new_paths)
        self._gsettings_set_rel(CUSTOM_SCHEMA, path, "name", CLIPVAULT_NAME)
        self._gsettings_set_rel(CUSTOM_SCHEMA, path, "command", CLIPVAULT_COMMAND)
        self._set_binding(path, binding)

        notes.append("Created new ClipVault binding")
        return {"path": path, "binding": binding, "notes": notes}

    def uninstall(self) -> bool:
        """Remove ClipVault custom keybinding if present.

        Returns:
            True if a binding was removed
        """
        existing = self.find_clipvault_binding()
        if not existing:
            return False

        path, _ = existing
        paths = self.list_custom_paths()
        new_paths = [p for p in paths if p != path]
        self._gsettings_set_list(SCHEMA, CUSTOM_KEY, new_paths)

        # Reset the vacated path
        with contextlib.suppress(Exception):
            self._run(
                ["gsettings", "reset-recursively", f"{CUSTOM_SCHEMA}:{path}"],
                capture_output=True,
                check=False,
            )

        logger.info(f"Removed ClipVault shortcut at {path}")
        return True

    def set_binding(self, binding: str) -> dict:
        """Change the ClipVault shortcut accelerator (installs if missing)."""
        return self.install(binding=binding)

    def _set_binding(self, path: str, binding: str):
        self._gsettings_set_rel(CUSTOM_SCHEMA, path, "binding", binding)

    def _clear_super_v_from_tray(self):
        try:
            self._run(
                [
                    "gsettings",
                    "set",
                    "org.gnome.shell.keybindings",
                    "toggle-message-tray",
                    "[]",
                ],
                capture_output=True,
                check=False,
            )
        except Exception as e:
            logger.warning(f"Could not clear Super+V from tray: {e}")

    def _gsettings_get(self, schema: str, key: str) -> str:
        result = self._run(
            ["gsettings", "get", schema, key],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    def _gsettings_get_rel(self, schema: str, path: str, key: str) -> str:
        result = self._run(
            ["gsettings", "get", f"{schema}:{path}", key],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    def _gsettings_set_rel(self, schema: str, path: str, key: str, value: str):
        # String values need quoting for gsettings
        quoted = f"'{value}'" if not value.startswith("'") else value
        self._run(
            ["gsettings", "set", f"{schema}:{path}", key, quoted],
            capture_output=True,
            check=True,
        )

    def _gsettings_set_list(self, schema: str, key: str, paths: list[str]):
        formatted = format_gsettings_list(paths)
        self._run(
            ["gsettings", "set", schema, key, formatted],
            capture_output=True,
            check=True,
        )


def parse_gsettings_list(raw: str) -> list[str]:
    """Parse gsettings array output into a Python list of paths.

    Handles: @as [], [], ['/path/'], ['/a/', '/b/']
    """
    raw = raw.strip()
    if raw.startswith("@as "):
        raw = raw[4:]
    if raw in ("[]", ""):
        return []

    # Use a lenient parser: extract quoted strings
    import re

    return re.findall(r"'([^']+)'", raw)


def format_gsettings_list(paths: list[str]) -> str:
    """Format a list of paths as a gsettings array string."""
    if not paths:
        return "[]"
    inner = ", ".join(f"'{p}'" for p in paths)
    return f"[{inner}]"


def allocate_custom_path(existing: list[str]) -> str:
    """Allocate the next free customN/ path without clobbering existing."""
    used = set()
    for p in existing:
        # Extract trailing customN
        parts = p.rstrip("/").split("/")
        if parts:
            last = parts[-1]
            if last.startswith("custom"):
                with contextlib.suppress(ValueError):
                    used.add(int(last[6:]))

    n = 0
    while n in used:
        n += 1
    return f"{CUSTOM_PATH_PREFIX}custom{n}/"
