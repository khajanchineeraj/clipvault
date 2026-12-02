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


def _ruleset_ok_detail(**overrides):
    detail = {
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "bypass_actors": [],
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {"type": "pull_request"},
            {"type": "required_linear_history"},
        ],
    }
    detail.update(overrides)
    return detail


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
        detail = _ruleset_ok_detail(
            rules=[{"type": "deletion"}, {"type": "non_fast_forward"}],
        )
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
        detail = _ruleset_ok_detail(
            bypass_actors=[{"actor_id": 1, "actor_type": "Team"}],
        )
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

    def test_ruleset_integration_bypass_actor_fails(self):
        """GitHub App (Integration) bypass actors must fail closed."""
        listing = [{"id": 1, "name": "protect-main"}]
        detail = _ruleset_ok_detail(
            bypass_actors=[{"actor_id": 42, "actor_type": "Integration"}],
        )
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
        self.assertIn("Integration", str(ctx.exception))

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

    def test_deploy_key_missing_read_only_fails(self):
        keys = [{"id": 1, "title": "mystery-key"}]
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=keys),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_deploy_keys("tok")
        self.assertIn("read_only", str(ctx.exception))

    def test_deploy_key_non_boolean_read_only_fails(self):
        keys = [{"id": 1, "title": "weird-key", "read_only": "yes"}]
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=keys),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_deploy_keys("tok")
        self.assertIn("boolean", str(ctx.exception))

    def test_pending_invitation_fails(self):
        invites = [{"id": 9, "invitee": {"login": "someone"}}]
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=invites),
            self.assertRaises(self.mod.AccessError) as ctx,
        ):
            self.mod.check_invitations("tok")
        self.assertIn("someone", str(ctx.exception))

    def test_app_check_ok_when_ruleset_zero_bypass(self):
        notes = self.mod.check_app_installations(ruleset_zero_bypass=True)
        self.assertTrue(any("app write path OK" in n for n in notes))
        self.assertTrue(any("zero bypass_actors" in n for n in notes))

    def test_app_check_fails_without_ruleset_zero_bypass(self):
        with self.assertRaises(self.mod.AccessError) as ctx:
            self.mod.check_app_installations(ruleset_zero_bypass=False)
        self.assertIn("App protection unverified", str(ctx.exception))
        self.assertIn("bypass_actors", str(ctx.exception))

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
        detail = _ruleset_ok_detail()
        del detail["bypass_actors"]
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
        detail = _ruleset_ok_detail(
            conditions={
                "ref_name": {
                    "include": ["~DEFAULT_BRANCH"],
                    "exclude": ["refs/heads/main"],
                }
            },
        )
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
        detail = _ruleset_ok_detail(
            conditions={
                "ref_name": {
                    "include": ["~DEFAULT_BRANCH"],
                    "exclude": ["refs/heads/*"],
                }
            },
        )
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
        detail = _ruleset_ok_detail()
        with (
            mock.patch.object(self.mod, "api_get_paginated", return_value=listing),
            mock.patch.object(
                self.mod,
                "api_get",
                side_effect=[{"default_branch": "main"}, detail],
            ),
        ):
            notes, zero_bypass = self.mod.check_ruleset("tok")
        self.assertTrue(zero_bypass)
        self.assertTrue(any("ruleset OK" in n for n in notes))
        self.assertTrue(any("apps cannot bypass" in n for n in notes))

    def test_exclude_hits_helper_glob(self):
        hits = self.mod.exclude_hits_default_branch(["refs/heads/*"], "main")
        self.assertEqual(hits, ["refs/heads/*"])
        self.assertEqual(self.mod.exclude_hits_default_branch([], "main"), [])

    def test_run_checks_wires_ruleset_zero_bypass_into_app_check(self):
        listing = [{"id": 1, "name": "protect-main"}]
        detail = _ruleset_ok_detail()
        collabs = [
            {
                "login": "khajanchineeraj",
                "permissions": {
                    "admin": True,
                    "maintain": True,
                    "push": True,
                    "pull": True,
                },
            }
        ]

        def fake_paginated(_token, path):
            if "collaborators" in path:
                return collabs
            if path.endswith("/rulesets"):
                return listing
            if path.endswith("/keys"):
                return []
            if path.endswith("/invitations"):
                return []
            raise AssertionError(path)

        def fake_get(_token, path, **_kwargs):
            if path.endswith("/clipvault") and "/rulesets/" not in path:
                return {"default_branch": "main"}
            if "/rulesets/" in path:
                return detail
            raise AssertionError(path)

        with (
            mock.patch.object(self.mod, "api_get_paginated", side_effect=fake_paginated),
            mock.patch.object(self.mod, "api_get", side_effect=fake_get),
        ):
            notes = self.mod.run_checks("tok")
        self.assertTrue(any("app write path OK" in n for n in notes))
        self.assertTrue(any("apps cannot bypass" in n for n in notes))


if __name__ == "__main__":
    unittest.main()
