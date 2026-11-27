"""Ensure the published app ID is consistent across modules."""

import unittest

from clipvault import APP_ID, APP_PATH, KEYRING_SCHEMA, PROJECT_URL


class TestAppId(unittest.TestCase):
    def test_app_id(self):
        self.assertEqual(APP_ID, "io.github.khajanchineeraj.ClipVault")

    def test_app_path(self):
        self.assertEqual(APP_PATH, "/io/github/khajanchineeraj/ClipVault")

    def test_keyring_schema(self):
        self.assertEqual(KEYRING_SCHEMA, "io.github.khajanchineeraj.ClipVault.EncryptionKey")

    def test_cli_and_tray_share_ids(self):
        from clipvault import cli, tray_helper

        self.assertEqual(cli.APP_ID, APP_ID)
        self.assertEqual(cli.APP_PATH, APP_PATH)
        self.assertEqual(tray_helper.APP_ID, APP_ID)
        self.assertEqual(tray_helper.APP_PATH, APP_PATH)

    def test_project_url(self):
        self.assertEqual(PROJECT_URL, "https://github.com/khajanchineeraj/clipvault")
