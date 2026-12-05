# Test plan: What's new

Bundled offline release notes, upgrade banner, and dismiss/open behaviour.

## Cases

- case: fresh-install-silent
  test: tests.test_whats_new.TestWhatsNew.test_fresh_install_does_not_show_notice

- case: upgrade-shows-until-seen
  test: tests.test_whats_new.TestWhatsNew.test_upgrade_shows_until_seen

- case: version-bump-once
  test: tests.test_whats_new.TestWhatsNew.test_recorded_version_change_shows_once

- case: dismiss-hides-no-open
  smoke: scripts/smoke_whats_new_clicks.py::dismiss

- case: open-from-banner-marks-seen
  smoke: scripts/smoke_whats_new_clicks.py::open_banner

- case: open-from-menu-marks-seen
  smoke: scripts/smoke_whats_new_clicks.py::open_menu
