# Releasing ClipVault

This document is the canonical release process (OpenSSF Best Practices:
release notes, unique versions, tagged releases, and trusted distribution).

## Versioning

- Use **Semantic Versioning** (`MAJOR.MINOR.PATCH`), e.g. `0.2.0`.
- Current version: `0.4.2` (`scripts/check_version_sync.py` checks this line too).
- Bump version in all of:
  - `pyproject.toml` (`version = "…"`)
  - `clipvault/__init__.py` (`__version__`)
  - `scripts/build_deb.sh` (`VERSION=…`)
  - `snap/snapcraft.yaml` (`version:`)
  - `data/io.github.khajanchineeraj.ClipVault.metainfo.xml` (`<release …>`)
  - `CHANGELOG.md` (new `## [x.y.z]` section with human-readable notes)
  - `flathub/io.github.khajanchineeraj.ClipVault.yml` (`tag:` / `commit:`)

Release tags are `v0.2.0` (leading `v`). The release workflow creates the tag
together with the GitHub Release; **never create or push a release tag by hand**
(`release.yml` refuses a version whose tag already exists).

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

Releases are published only by `.github/workflows/release.yml`, started by hand
(`workflow_dispatch`) from `main`. It never runs on a tag push.

1. **Bump the version** (list above) and the `CHANGELOG.md` section in a pull
   request; merge it once CI is green. `main` must also have a successful
   `repo access (live)` check on that commit (it runs on every push to `main`).
2. **Dry run** (the default, `dry_run=true`): every check and build runs, and
   the assets are uploaded as a workflow artifact. Nothing is tagged or
   published.

   ```bash
   VERSION=0.2.0   # the version in pyproject.toml
   gh workflow run release.yml --ref main -f version="$VERSION"
   gh run watch "$(gh run list --workflow release.yml -L1 --json databaseId -q '.[0].databaseId')"
   gh run download <run-id> -n release-dry-run -D dist/release-dry-run
   ```

   The run's summary shows the **release commit** (the full SHA it tested).
3. **Manual desktop check** (section below) with
   `dist/release-dry-run/assets/clipvault_<version>_all.deb`.
4. **Publish** that same commit. The `commit` input is required, and the run
   fails if `main` no longer points to it; then dry-run and desktop-check again.

   ```bash
   COMMIT=<release commit from the dry run>
   gh workflow run release.yml --ref main -f version="$VERSION" -f dry_run=false -f commit="$COMMIT"
   ```

What the workflow checks before it creates anything:

- `scripts/check_version_sync.py`: README, man pages, AppStream and docs carry
  the same version.
- `scripts/release_plan.py`: the version is `MAJOR.MINOR.PATCH`, equals
  `pyproject.toml`, has no tag yet, and is newer than every `v*` tag. Patch or
  minor/major is decided against the latest **published** GitHub Release.
- The `repo access (live)` check passed on the release commit.
- The full shared test suite (`test-suite.yml`) passes.
- **Mutation testing** (`mutmut.yml`) passes for **major and minor** releases;
  patch releases skip it. Survivors are listed under `[equivalent]` or
  `[accepted_untested]` in `tests/mutmut_equivalent_survivors.toml`.
- The `.deb` builds and gets a build-provenance attestation; `SHA256SUMS`
  (which lists every asset but the provenance files) gets one too. Both are hard gates.
- Both attestations are also written as release files
  (`scripts/release_provenance.py`): `clipvault_<version>.intoto.jsonl`
  (the signed SLSA provenance, one DSSE envelope per line) and the Sigstore
  bundles `clipvault_<version>_all.deb.sigstore.json` and `SHA256SUMS.sigstore.json`.
  OpenSSF Scorecard's Signed-Releases check reads these.

Only then does it create the `v<version>` tag and the GitHub Release, with the
`.deb`, `SHA256SUMS`, the provenance files, the CI report (`ci-report.md`,
`ci-report.junit.xml`), `unit-tests.junit.xml`, `coverage.xml` / `coverage.txt`,
and the mutmut files for major/minor releases. Release notes come from the
`CHANGELOG.md` section.

## Manual desktop check (before publishing)

Do this with the dry run's `.deb`, **before** the publishing run. Keep the
previous release installed on the desktop until this check.

CI covers headless sessions (Xvfb, sway, headless GNOME Shell) and the
`upgrade-deb` matrix (previous tag → HEAD with a real GNOME Keyring in a
container). It never runs on a real logged-in desktop. On an Ubuntu GNOME
desktop with the previous release installed (~10 minutes):

- [ ] Copy a plain text (e.g. `clipvault-release-check`)
- [ ] `sudo apt install ./dist/release-dry-run/assets/clipvault_<version>_all.deb`
      (upgrade in place)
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

## OpenSSF Best Practices badge check (each release)

The badge belongs to the project, not to one version, so a release needs no new
application. It only has to keep meeting the "passing" criteria. Before you
publish, confirm:

- [ ] `CHANGELOG.md` names every fixed vulnerability that already had a CVE
      (or equivalent) when the release was cut (`release_notes_vulns`)
- [ ] Major new features came with automated tests (`tests_are_added`)
- [ ] Ruff, Bandit and CodeQL ran on the release commit, and no medium or
      higher finding is left open (`static_analysis`, `static_analysis_fixed`)
- [ ] No publicly known medium or higher vulnerability has been open for more
      than 60 days (`vulnerabilities_fixed_60_days`)
- [ ] Every security report received in the last six months got a first
      reply within 14 days (`vulnerability_report_response`)
- [ ] If anything above, or any other badge answer, changed, update the entry
      on bestpractices.dev and
      [openssf-best-practices-answers.md](openssf-best-practices-answers.md)

## Verification after publish

Follow README **Verify your download**:

- [ ] `gh attestation verify` on the `.deb` and on `SHA256SUMS`
      (`--cert-identity …/release.yml@refs/heads/main`)
- [ ] `sha256sum -c SHA256SUMS`
- [ ] The release lists `clipvault_<version>.intoto.jsonl` and the two `.sigstore.json` files
- [ ] Optional: rebuild the `.deb` from the release tag and compare SHA-256

## Flathub / Snap Store

After the GitHub release is green:

1. Set `flathub/…yml` `commit:` to the `vX.Y.Z` SHA → [FLATHUB_SUBMISSION.md](FLATHUB_SUBMISSION.md)
2. Register/upload the snap → [SNAP_STORE.md](SNAP_STORE.md)

## Security releases

Follow [SECURITY.md](../SECURITY.md): fix on `main`, cut a patch release, and
coordinate disclosure via GitHub Security Advisories.
