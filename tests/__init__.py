"""Tests for ClipVault.

Importing this package (``python3 -m unittest tests.test_x``, as mutmut and the
fix-regression gate do) points HOME and the XDG base directories at a throwaway
directory, so no test or mutant can write the user's real ~/.config/clipvault
(CV-15). ``scripts/run_unit_tests.sh`` does the same for ``discover -s tests``,
which imports test modules without this package.
"""

import atexit
import os
import shutil
import site
import tempfile

# Keep pip --user packages (coverage, mutmut) importable in child interpreters.
os.environ.setdefault("PYTHONUSERBASE", site.getuserbase())

SANDBOX_HOME = tempfile.mkdtemp(prefix="clipvault-tests-home-")
atexit.register(shutil.rmtree, SANDBOX_HOME, ignore_errors=True)
os.environ["HOME"] = SANDBOX_HOME
for _var, _sub in (
    ("XDG_CONFIG_HOME", ".config"),
    ("XDG_DATA_HOME", ".local/share"),
    ("XDG_CACHE_HOME", ".cache"),
    ("XDG_STATE_HOME", ".local/state"),
):
    os.environ[_var] = os.path.join(SANDBOX_HOME, _sub)
    os.makedirs(os.environ[_var], exist_ok=True)
