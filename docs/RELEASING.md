# Releasing ClipVault

This document is the canonical release process (OpenSSF Best Practices:
release notes, unique versions, tagged releases, and trusted distribution).

## Versioning

- Use **Semantic Versioning** (`MAJOR.MINOR.PATCH`), e.g. `0.1.1`.
- Bump version in all of:
  - `pyproject.toml` (`version = "…"`)
  - `clipvault/__init__.py` (`__version__`)
  - `scripts/build_deb.sh` (`VERSION=…`)
  - `data/io.github.khajanchineeraj.ClipVault.metainfo.xml` (`<release …>`)
  - `CHANGELOG.md` (new `## [x.y.z]` section with human-readable notes)

Git tags are annotated: `v0.1.1` (leading `v`).

## Changelog / release notes

- Write **human-readable** notes in `CHANGELOG.md` (not a raw `git log`).
- Summarize user-facing changes and upgrade impact.
- If a release fixes a **publicly known** vulnerability that already had a CVE
  (or equivalent) when the release was cut, name it in the CHANGELOG section.

## Reproducible `.deb`

`scripts/build_deb.sh` produces a bit-for-bit reproducible package when
`SOURCE_DATE_EPOCH` is fixed (default: last git commit time):

- Clamped mtimes, `dpkg-deb --root-owner-group`, stable modes and sorted `md5sums`
- `gzip -9n` for `changelog.gz`; `dpkg-deb -Zgzip -z9 --uniform-compression`
- Strips `__pycache__`, `*.pyc`, generated `icon-theme`

Verify locally:

```bash
./scripts/check_reproducible_deb.sh
```

CI runs the same check on every push/PR (`reproducible-deb` job).

## Steps

Preferred helper:

```bash
./scripts/release.sh 0.1.1          # local: test, build .deb, create tag
./scripts/release.sh 0.1.1 --push   # also push branch + tag to origin
```

Then push the tag to GitHub (if not already):

```bash
git push github main
git push github v0.1.1
```

The **Release** workflow (`.github/workflows/release.yml`) on tag `v*`:

1. Runs ruff, bandit, unit tests, and the reproducible `.deb` check  
2. Builds `dist/clipvault_<version>_all.deb`  
3. Writes `SHA256SUMS`  
4. Keyless Sigstore signs the `.deb` and `SHA256SUMS` (`cosign sign-blob` → `.sigstore` bundles)  
5. Attempts GitHub **build provenance** attestation (`actions/attest-build-provenance`; non-fatal on private/free plans)  
6. Creates a GitHub Release attaching `.deb`, `SHA256SUMS`, and both `.sigstore` bundles

## Verification after publish

Follow README **Verify your download**:

- [ ] `sha256sum -c SHA256SUMS`
- [ ] `cosign verify-blob` for the `.deb` and `SHA256SUMS`
- [ ] `gh attestation verify` (may be unavailable on private repos)
- [ ] Optional: rebuild from the release tag and compare SHA-256
- [ ] `sudo apt install ./clipvault_<version>_all.deb` on Ubuntu 22.04/24.04

## Security releases

Follow [SECURITY.md](../SECURITY.md): fix on `main`, cut a patch release, and
coordinate disclosure via GitHub Security Advisories.
