# Releasing ClipVault

This document is the canonical release process (OpenSSF Best Practices:
release notes, unique versions, tagged releases).

## Versioning

- Use **Semantic Versioning** (`MAJOR.MINOR.PATCH`), e.g. `0.1.0`.
- Bump version in all of:
  - `pyproject.toml` (`version = "…"`)
  - `clipvault/__init__.py` (`__version__`)
  - `scripts/build_deb.sh` (`VERSION=…`)
  - `data/io.github.khajanchineeraj.ClipVault.metainfo.xml` (`<release …>`)
  - `CHANGELOG.md` (new `## [x.y.z]` section with human-readable notes)

Git tags are annotated: `v0.1.0` (leading `v`).

## Changelog / release notes

- Write **human-readable** notes in `CHANGELOG.md` (not a raw `git log`).
- Summarize user-facing changes and upgrade impact.
- If a release fixes a **publicly known** vulnerability that already had a CVE
  (or equivalent) when the release was cut, name it in the CHANGELOG section.

## Steps

Preferred helper:

```bash
./scripts/release.sh 0.2.0          # local: test, build .deb, create tag
./scripts/release.sh 0.2.0 --push   # also push branch + tag to origin
```

Then push the tag to GitHub (if not already):

```bash
git push github main
git push github v0.2.0
```

The **Release** workflow (`.github/workflows/release.yml`) on tag `v*`:

1. Runs ruff, bandit, and unit tests  
2. Builds `dist/clipvault_<version>_all.deb`  
3. Creates a GitHub Release with CHANGELOG excerpt and attaches the `.deb`

## Verification after publish

- [ ] CI is green on `main`
- [ ] Release page lists the `.deb` and CHANGELOG notes
- [ ] `sudo apt install ./clipvault_<version>_all.deb` works on Ubuntu 22.04/24.04

## Security releases

Follow [SECURITY.md](../SECURITY.md): fix on `main`, cut a patch release, and
coordinate disclosure via GitHub Security Advisories.
