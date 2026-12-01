"""Unit tests for scripts/check_repo_access.py (mocked GitHub API)."""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_repo_access.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_repo_access", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_repo_access"] = mod
    spec.loader.exec_module(mod)
    return mod


class TestRepoAccessGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load()

    def test_missing_token_fails(self):
        with (
            mock.patch.object(self.mod, "_token_from_env", return_value=None),
            mock.patch.object(self.mod, "_token_from_gh", return_value=None),
            self.assertRaises(self.mod.AccessError),
        ):
            self.mod.resolve_token()

    def test_scrub_token_env_removes_credentials(self):
        os.environ["CLIPVAULT_REPO_ACCESS_TOKEN"] = "secret-pat"
        os.environ["GITHUB_TOKEN"] = "secret-gh"
        os.environ["GH_TOKEN"] = "secret-gh2"
        try:
            self.mod.scrub_token_env()
            self.assertNotIn("CLIPVAULT_REPO_ACCESS_TOKEN", os.environ)
            self.assertNotIn("GITHUB_TOKEN", os.environ)
            self.assertNotIn("GH_TOKEN", os.environ)
        finally:
            for k in (
                "CLIPVAULT_REPO_ACCESS_TOKEN",
                "GITHUB_TOKEN",
                "GH_TOKEN",
            ):
                os.environ.pop(k, None)

    def test_extra_privileged_collaborator_fails(self):
        collabs = [
            {
                "login": "khajanchineeraj",
                "permissions": {
                    "admin": True,
                    "maintain": True,
                    "push": True,
                    "pull": True,
                },
            },
            {
                "login": "evil-user",
                "permissions": {
                    "admin": False,
                    "maintain": False,
                    "push": True,
                    "pull": True,
                },
            },
        ]
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=collabs),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_collaborators("tok")
        self.assertIn("evil-user", str(ctx.exception))

    def test_collaborator_missing_permissions_fails(self):
        collabs = [{"login": "khajanchineeraj"}]
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=collabs),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_collaborators("tok")
        self.assertIn("permissions", str(ctx.exception))

    def test_ruleset_missing_rule_fails(self):
        listing = [{"id": 1, "name": "protect-main"}]
        detail = {
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"]}},
            "bypass_actors": [],
            "rules": [{"type": "deletion"}, {"type": "non_fast_forward"}],
        }
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=listing),
            mock.patch.object(
                self.mod,
                "api_get",
                side_effect=[{"default_branch": "main"}, detail],
            ),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_ruleset("tok")
        self.assertIn("missing rules", str(ctx.exception))

    def test_ruleset_bypass_actors_fails(self):
        listing = [{"id": 1, "name": "protect-main"}]
        detail = {
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"]}},
            "bypass_actors": [{"actor_id": 1, "actor_type": "Integration"}],
            "rules": [
                {"type": "deletion"},
                {"type": "non_fast_forward"},
                {"type": "pull_request"},
                {"type": "required_linear_history"},
            ],
        }
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=listing),
            mock.patch.object(
                self.mod,
                "api_get",
                side_effect=[{"default_branch": "main"}, detail],
            ),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_ruleset("tok")
        self.assertIn("bypass_actors", str(ctx.exception))

    def test_writable_deploy_key_fails(self):
        keys = [
            {"id": 1, "title": "ci-ro", "read_only": True},
            {"id": 2, "title": "bad-rw", "read_only": False},
        ]
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=keys),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_deploy_keys("tok")
        self.assertIn("bad-rw", str(ctx.exception))

    def test_pending_invitation_fails(self):
        invites = [{"id": 9, "invitee": {"login": "someone"}}]
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=invites),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_invitations("tok")
        self.assertIn("someone", str(ctx.exception))

    def test_contents_write_app_not_allowlisted_fails(self):
        installations = [
            {
                "id": 42,
                "app_slug": "coderabbitai",
                "permissions": {"contents": "write", "pull_requests": "write"},
            }
        ]

        def fake_keyed(_token, path, key, **_kwargs):
            if path.endswith("/installations") and key == "installations":
                return installations
            raise AssertionError((path, key))

        with (
            mock.patch.object(self.mod, "api_get_paginated_keyed", side_effect=fake_keyed),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_app_installations("tok")
        self.assertIn("coderabbitai", str(ctx.exception))

    def test_dependabot_contents_write_allowed(self):
        installations = [
            {
                "id": 7,
                "app_slug": "dependabot",
                "permissions": {"contents": "write"},
            }
        ]

        def fake_keyed(_token, path, key, **_kwargs):
            if path.endswith("/installations") and key == "installations":
                return installations
            raise AssertionError((path, key))

        with mock.patch.object(self.mod, "api_get_paginated_keyed", side_effect=fake_keyed):
            notes = self.mod.check_app_installations("tok")
        self.assertTrue(any("dependabot" in n for n in notes))

    def test_empty_app_inventory_fails(self):
        with (
            mock.patch.object(self.mod, "api_get_paginated_keyed", return_value=[]),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_app_installations("tok")
        self.assertIn("Incomplete app inventory", str(ctx.exception))

    def test_app_missing_permissions_fails(self):
        installations = [{"id": 7, "app_slug": "dependabot"}]

        def fake_keyed(_token, path, key, **_kwargs):
            return installations

        with (
            mock.patch.object(self.mod, "api_get_paginated_keyed", side_effect=fake_keyed),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_app_installations("tok")
        self.assertIn("permissions", str(ctx.exception))

    def test_app_missing_contents_perm_fails(self):
        installations = [
            {"id": 7, "app_slug": "dependabot", "permissions": {"metadata": "read"}}
        ]

        def fake_keyed(_token, path, key, **_kwargs):
            return installations

        with (
            mock.patch.object(self.mod, "api_get_paginated_keyed", side_effect=fake_keyed),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_app_installations("tok")
        self.assertIn("contents", str(ctx.exception))

    def test_http_error_fails_not_skip(self):
        with (
            mock.patch.object(
                self.mod,
                "api_get_paginated",
                side_effect=self.mod.AccessError("GitHub API HTTP 403 for /keys"),
            ),
            self.assertRaises(self.mod.AccessError),
        ):
            self.mod.check_deploy_keys("tok")

    def test_ruleset_missing_bypass_actors_fails(self):
        listing = [{"id": 1, "name": "protect-main"}]
        detail = {
            "enforcement": "active",
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
            "rules": [
                {"type": "deletion"},
                {"type": "non_fast_forward"},
                {"type": "pull_request"},
                {"type": "required_linear_history"},
            ],
        }
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=listing),
            mock.patch.object(
                self.mod,
                "api_get",
                side_effect=[
                    {"default_branch": "main"},
                    detail,
                ],
            ),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_ruleset("tok")
        self.assertIn("bypass_actors", str(ctx.exception))

    def test_ruleset_exclude_default_branch_fails(self):
        listing = [{"id": 1, "name": "protect-main"}]
        detail = {
            "enforcement": "active",
            "conditions": {
                "ref_name": {
                    "include": ["~DEFAULT_BRANCH"],
                    "exclude": ["refs/heads/main"],
                }
            },
            "bypass_actors": [],
            "rules": [
                {"type": "deletion"},
                {"type": "non_fast_forward"},
                {"type": "pull_request"},
                {"type": "required_linear_history"},
            ],
        }
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=listing),
            mock.patch.object(
                self.mod,
                "api_get",
                side_effect=[{"default_branch": "main"}, detail],
            ),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_ruleset("tok")
        self.assertIn("excluded", str(ctx.exception))

    def test_ruleset_exclude_glob_default_branch_fails(self):
        listing = [{"id": 1, "name": "protect-main"}]
        detail = {
            "enforcement": "active",
            "conditions": {
                "ref_name": {
                    "include": ["~DEFAULT_BRANCH"],
                    "exclude": ["refs/heads/*"],
                }
            },
            "bypass_actors": [],
            "rules": [
                {"type": "deletion"},
                {"type": "non_fast_forward"},
                {"type": "pull_request"},
                {"type": "required_linear_history"},
            ],
        }
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=listing),
            mock.patch.object(
                self.mod,
                "api_get",
                side_effect=[{"default_branch": "main"}, detail],
            ),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_ruleset("tok")
        self.assertIn("excluded", str(ctx.exception))

    def test_ruleset_ok_with_explicit_empty_bypass(self):
        listing = [{"id": 1, "name": "protect-main"}]
        detail = {
            "enforcement": "active",
            "conditions": {
                "ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}
            },
            "bypass_actors": [],
            "rules": [
                {"type": "deletion"},
                {"type": "non_fast_forward"},
                {"type": "pull_request"},
                {"type": "required_linear_history"},
            ],
        }
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=listing),
            mock.patch.object(
                self.mod,
                "api_get",
                side_effect=[{"default_branch": "main"}, detail],
            ),
        ):
            notes = self.mod.check_ruleset("tok")
        self.assertTrue(any("ruleset OK" in n for n in notes))

    def test_exclude_hits_helper_glob(self):
        hits = self.mod.exclude_hits_default_branch(["refs/heads/*"], "main")
        self.assertEqual(hits, ["refs/heads/*"])
        self.assertEqual(self.mod.exclude_hits_default_branch([], "main"), [])

    def test_paginated_keyed_total_count_mismatch_fails(self):
        class Resp:
            def __init__(self, payload):
                self._payload = payload
                self.headers = {"Link": ""}
                self.status = 200

            def read(self):
                import json

                return json.dumps(self._payload).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(_req, timeout=30):
            del timeout
            return Resp({"installations": [{"id": 1}], "total_count": 2})

        with (
            mock.patch.object(self.mod.urllib.request, "urlopen", side_effect=fake_urlopen),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.api_get_paginated_keyed(
                "tok",
                "/repos/o/r/installations",
                "installations",
                require_total_count=True,
            )
        self.assertIn("Incomplete pagination", str(ctx.exception))

    def test_app_check_requires_total_count(self):
        seen = {}

        def fake_keyed(_token, path, key, **kwargs):
            seen["kwargs"] = kwargs
            return [
                {
                    "id": 7,
                    "app_slug": "dependabot",
                    "permissions": {"contents": "write"},
                }
            ]

        with mock.patch.object(self.mod, "api_get_paginated_keyed", side_effect=fake_keyed):
            self.mod.check_app_installations("tok")
        self.assertTrue(seen["kwargs"].get("require_total_count"))


if __name__ == "__main__":
    unittest.main()
