# Releasing ClipVault

This document is the canonical release process (OpenSSF Best Practices:
release notes, unique versions, tagged releases, and trusted distribution).

## Versioning

- Use **Semantic Versioning** (`MAJOR.MINOR.PATCH`), e.g. `0.2.0`.
- Bump version in all of:
  - `pyproject.toml` (`version = "…"`)
  - `clipvault/__init__.py` (`__version__`)
  - `scripts/build_deb.sh` (`VERSION=…`)
  - `snap/snapcraft.yaml` (`version:`)
  - `data/io.github.khajanchineeraj.ClipVault.metainfo.xml` (`<release …>`)
  - `CHANGELOG.md` (new `## [x.y.z]` section with human-readable notes)
  - `flathub/io.github.khajanchineeraj.ClipVault.yml` (`tag:` / `commit:`)

Git tags are annotated: `v0.2.0` (leading `v`).

## Changelog / release notes

- Write **human-readable** notes in `CHANGELOG.md` (not a raw `git log`).
- Summarize user-facing changes and upgrade impact.
- If a release fixes a **publicly known** vulnerability that already had a CVE
  (or equivalent) when the release was cut, name it in the CHANGELOG section.

## Reproducible `.deb`

`scripts/build_deb.sh` produces a bit-for-bit reproducible package when
`SOURCE_DATE_EPOCH` is fixed (default: last git commit time).

Verify locally:

```bash
./scripts/check_reproducible_deb.sh
```

CI runs the same check on every push/PR (`reproducible-deb` job).

## Steps

Preferred helper:

```bash
./scripts/ci_local.sh               # 1. full suite; builds dist/*.deb
# 2. Manual desktop check (section below) with that .deb — before any tag
./scripts/release.sh 0.2.0          # 3. local: test, build .deb, create tag
./scripts/release.sh 0.2.0 --push   #    or also push branch + tag to origin
```

Then push the tag to GitHub (if not already):

```bash
git push github main
git push github v0.2.0
```

**Do not tag until local CI is green** on the commit you intend to release
([docs/TESTING.md](TESTING.md) hard-fail rules). Full `./scripts/ci_local.sh`
(default, **not** `CLIPVAULT_CI_QUICK=1`) enforces UI-action inventory,
test-plan mapping, per-file coverage floors, `fix:` regression tests, and
**mutmut** survivor thresholds — all must stay green before a release tag.
Survivors are listed under `[equivalent]` or `[accepted_untested]` in
`tests/mutmut_equivalent_survivors.toml`. Mutation testing is a release/full-ci
gate only (also a weekly scheduled GHA run); it is not part of the PR / shared
`test-suite.yml` path.

Preferred when Actions minutes are limited:

```bash
./scripts/ci_local.sh                 # 1. full suite including mutmut
# 2. Manual desktop check (section below) — release_local.sh tags and publishes
./scripts/release_local.sh 0.3.8 --skip-ci   # 3. tag + GitHub release
```

`--skip-ci` reuses the reports from step 1 instead of rerunning CI on the host.
Use it only when full CI passed on the exact HEAD you release and its matching
reports are still in `dist/`; the script refuses reports for any other commit
or tree. Without the flag it reruns full CI on the host first.

`release_local.sh` requires full `ci_local.sh` green on the exact HEAD (local
`repo-access` may SKIP), requires GitHub check-run **`repo access (live)`**
success on that same SHA, builds assets + `SHA256SUMS`, attempts cosign
keyless (skipped without OIDC), tags, and runs `gh release create` with
uploads. Attached CI artifacts (when present): `ci-report.md`,
`ci-report.junit.xml` (high-level), `unit-tests.junit.xml` (per-test),
`coverage.xml` / `coverage.txt`, and mutmut survivors when the full suite ran.
It also runs `scripts/check_version_sync.py` so README/man/AppStream/docs
cannot ship a stale version string.

GHA `.github/workflows/release.yml` is **workflow_dispatch-only** (no tag
auto-publish) so tagging does not burn the suite. That workflow runs the
shared test suite **and** a required `mutmut` job
(`.github/workflows/mutmut.yml`). The same mutmut workflow also runs on a
weekly schedule (`workflow_dispatch` available for ad-hoc runs).

## Manual desktop check (before tagging)

Do this **after** the full CI run and **before** `release.sh` /
`release_local.sh`: both create the tag, and `release_local.sh` also publishes.
Run full CI in the Docker runner (`scripts/ci_docker.sh`) or on another
machine, so the desktop keeps the previous release installed until this check.

CI covers headless sessions (Xvfb, sway, headless GNOME Shell) and the
`upgrade-deb` matrix (previous tag → HEAD with a real GNOME Keyring in a
container). It never runs on a real logged-in desktop. On an Ubuntu GNOME
desktop with the previous release installed (~10 minutes):

- [ ] Copy a plain text (e.g. `clipvault-release-check`)
- [ ] `sudo apt install ./dist/clipvault_<version>_all.deb` (upgrade in place)
- [ ] Log out and back in; open ClipVault from the shortcut
- [ ] Old history is readable: the plain text from before the upgrade is
      there (key came from the login keyring, no
      `~/.local/share/clipvault/.keyfile`)
- [ ] The What's new notice appears once; after dismiss it does not return
- [ ] Copy a **new** password-like string (e.g. `Xq9!vT4#mZ2$wL7&pR`). With
      default settings sensitive items are memory-only, so one copied before
      the logout is gone by design.
- [ ] That entry is masked (`••••••••  Hidden secret`)
- [ ] Eye button: from Auto, the first click selects **Always mask** (still
      hidden) and the second selects **Always show**, which reveals it in the
      window only; the tray "recent" menu still shows it masked
- [ ] Dark mode: text and icons stay readable

## Verification after publish

Follow README **Verify your download**:

- [ ] `sha256sum -c SHA256SUMS`
- [ ] `cosign verify-blob` for each asset and `SHA256SUMS`
- [ ] `gh attestation verify` on the `.deb` (may be unavailable on private repos)
- [ ] Optional: rebuild the `.deb` from the release tag and compare SHA-256

## Flathub / Snap Store

After the GitHub release is green:

1. Set `flathub/…yml` `commit:` to the `vX.Y.Z` SHA → [FLATHUB_SUBMISSION.md](FLATHUB_SUBMISSION.md)
2. Register/upload the snap → [SNAP_STORE.md](SNAP_STORE.md)

## Security releases

Follow [SECURITY.md](../SECURITY.md): fix on `main`, cut a patch release, and
coordinate disclosure via GitHub Security Advisories.
