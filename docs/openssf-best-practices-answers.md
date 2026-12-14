# OpenSSF Best Practices — Passing criteria answers

Reference: [FLOSS Best Practices Criteria (Passing)](https://www.bestpractices.dev/en/criteria/0)

Project: [github.com/khajanchineeraj/clipvault](https://github.com/khajanchineeraj/clipvault)

Use this file when filling the [Best Practices badge questionnaire](https://www.bestpractices.dev/).
Statuses: **Met** / **Unmet** / **N/A**. Items marked **OWNER** need maintainer action in GitHub settings or on the badge site.

Last checked against the repository: 2026-12-14 (release 0.4.2). All 67 passing criteria are listed.
Only one MUST criterion is not met yet: **vulnerability_report_private** (private vulnerability reporting must be turned on).

---

## Basics

### Basic project website content

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **description_good** | Met | README one-line pitch + features: https://github.com/khajanchineeraj/clipvault/blob/main/README.md |
| **interact** | Met | Obtain (Install sections), feedback (issues), contribute (Contributing): https://github.com/khajanchineeraj/clipvault/blob/main/README.md |
| **contribution** | Met | Pull-request process documented: https://github.com/khajanchineeraj/clipvault/blob/main/CONTRIBUTING.md |
| **contribution_requirements** | Met | Coding style (ruff), test policy, security constraints: https://github.com/khajanchineeraj/clipvault/blob/main/CONTRIBUTING.md |

### FLOSS license

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **floss_license** | Met | GPL-3.0-or-later |
| **floss_license_osi** | Met | GPL-3.0-or-later is OSI-approved |
| **license_location** | Met | https://github.com/khajanchineeraj/clipvault/blob/main/LICENSE |

### Documentation

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **documentation_basics** | Met | Install, usage, troubleshooting in README: https://github.com/khajanchineeraj/clipvault/blob/main/README.md |
| **documentation_interface** | Met | CLI and shortcuts documented in README; preferences described: https://github.com/khajanchineeraj/clipvault/blob/main/README.md |

### Other

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **sites_https** | Met | github.com HTTPS for repo, issues, releases |
| **discussion** | Met | GitHub Issues + Pull Requests (searchable, URL-addressable, no proprietary client required) |
| **english** | Met | Docs and issue templates are in English |
| **maintained** | Met | Active `main` development and GitHub Actions CI |

---

## Change Control

### Public version-controlled source repository

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **repo_public** | Met | Public GitHub repository: https://github.com/khajanchineeraj/clipvault |
| **repo_track** | Met | Git history on GitHub |
| **repo_interim** | Met | Full development history on `main`, not release-only tarballs |
| **repo_distributed** | Met | Git |

### Unique version numbering

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **version_unique** | Met | Each release has a unique `MAJOR.MINOR.PATCH` version (current `0.4.2`, tag `v0.4.2`) |
| **version_semver** | Met | Semantic Versioning documented in https://github.com/khajanchineeraj/clipvault/blob/main/docs/RELEASING.md |
| **version_tags** | Met | Git tag `v<version>` per release, created by `release.yml`: https://github.com/khajanchineeraj/clipvault/tags |

### Release notes

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **release_notes** | Met | Human-readable CHANGELOG and GitHub Release body: https://github.com/khajanchineeraj/clipvault/blob/main/CHANGELOG.md |
| **release_notes_vulns** | N/A | No publicly known CVE-assigned vulnerabilities fixed yet; process requires naming them in CHANGELOG when applicable (docs/RELEASING.md) |

---

## Reporting

### Bug-reporting process

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **report_process** | Met | https://github.com/khajanchineeraj/clipvault/issues/new/choose and CONTRIBUTING.md |
| **report_tracker** | Met | GitHub Issues |
| **report_responses** | Met | No bug reports from users so far (the only issues were opened by the maintainer or a bot, and are closed). The maintainer acknowledges every new report: https://github.com/khajanchineeraj/clipvault/issues |
| **enhancement_responses** | Met | No enhancement requests from users so far; new requests get a response under the same process |
| **report_archive** | Met | https://github.com/khajanchineeraj/clipvault/issues |

### Vulnerability report process

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **vulnerability_report_process** | Met | https://github.com/khajanchineeraj/clipvault/blob/main/SECURITY.md |
| **vulnerability_report_private** | Unmet until enabled (**OWNER**) | SECURITY.md sends reporters to GitHub private vulnerability reporting: https://github.com/khajanchineeraj/clipvault/security/advisories/new. The setting is **off** as of 2026-12-14, so that link does not work for outside reporters yet. Turn it on under Settings → Advanced Security (or Code security) → Private vulnerability reporting, then mark Met. |
| **vulnerability_report_response** | N/A | No vulnerability reports in the last 6 months. SECURITY.md commits to an initial response within 14 days. |

---

## Quality

### Working build system

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **build** | Met | `./install.sh` and `./scripts/build_deb.sh` rebuild from source |
| **build_common_tools** | Met | bash, dpkg-deb, Python 3, apt |
| **build_floss_tools** | Met | All FLOSS toolchain |

### Automated test suite

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **test** | Met | `./scripts/run_unit_tests.sh` (unittest + coverage floor); documented in CONTRIBUTING (Testing) and https://github.com/khajanchineeraj/clipvault/blob/main/docs/TESTING.md |
| **test_invocation** | Met | Standard Python `unittest`; one script runs the suite |
| **test_most** | Met | Line coverage floor of 92% enforced in CI (`.coveragerc`); coverage report attached to every GitHub Release |
| **test_continuous_integration** | Met | GitHub Actions `ci.yml` runs the full test suite on every PR and push to `main`; every job is a required check |

### New functionality testing

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **test_policy** | Met | CONTRIBUTING “Testing Requirements” policy |
| **tests_are_added** | Met | Recent changes shipped with tests under `tests/`; a `fix:` commit must add a regression test (`scripts/check_fix_has_regression.py`) |
| **tests_documented_added** | Met | Documented in CONTRIBUTING + PR template checklist |

### Warning flags

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **warnings** | Met | Ruff (lint + format) and Bandit run in CI (`.github/workflows/test-suite.yml`, called by `ci.yml`) |
| **warnings_fixed** | Met | CI fails on any ruff finding or medium+ Bandit finding; the check is required before merge |
| **warnings_strict** | Met | Ruff select set in `pyproject.toml`; bandit `-ll` |

---

## Security

### Secure development knowledge

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **know_secure_design** | Met (**OWNER** attest) | Maintainer designs threat model in SECURITY.md (encryption, offline, least privilege). Questionnaire: attest yes. |
| **know_common_errors** | Met (**OWNER** attest) | SECURITY.md covers key handling, clipboard leakage, same-user malware limits; bandit/CodeQL used. Questionnaire: attest yes. |

### Cryptographic practices

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **crypto_published** | Met | AES-256-GCM via PyCA `cryptography`; documented in SECURITY.md |
| **crypto_call** | Met | Uses `cryptography`; no home-grown ciphers |
| **crypto_floss** | Met | FLOSS libraries |
| **crypto_keylength** | Met | AES-256; 256-bit keys |
| **crypto_working** | Met | No broken defaults (no MD5/DES/RC4 for security mechanisms) |
| **crypto_weaknesses** | Met | AES-GCM; SHA-256 only for content hashes / dedupe (not as a password KDF) |
| **crypto_pfs** | N/A | No network key-agreement / session protocol |
| **crypto_password_storage** | N/A | ClipVault stores no passwords or PINs (the app lock was removed, CV-27) |
| **crypto_random** | Met | Key/nonce generation via cryptographic RNG in `cryptography` / OS CSPRNG |

### Secured delivery

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **delivery_mitm** | Met | HTTPS GitHub Releases / git over HTTPS |
| **delivery_unsigned** | Met | Releases published by `release.yml` ship `SHA256SUMS` plus GitHub build provenance attestations (Sigstore keyless) for the `.deb` and `SHA256SUMS`; no http:// hash-only distribution. Verify steps: https://github.com/khajanchineeraj/clipvault/blob/main/README.md |

### Publicly known vulnerabilities fixed

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **vulnerabilities_fixed_60_days** | Met | No known unpatched medium+ public vulns in the project itself |
| **vulnerabilities_critical_fixed** | Met | Policy in SECURITY.md; none outstanding |

### Other security issues

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **no_leaked_credentials** | Met | No secrets in repo; `.gitignore` excludes `.env`, keys, `dist/*.deb` |

---

## Analysis

### Static code analysis

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **static_analysis** | Met | Ruff and Bandit on every PR; CodeQL (`.github/workflows/codeql.yml`) weekly and on demand |
| **static_analysis_common_vulnerabilities** | Met | Bandit + CodeQL security queries |
| **static_analysis_fixed** | Met | Policy: fix medium+ before merge / timely after confirmation |
| **static_analysis_often** | Met | Ruff and Bandit on every PR and push to `main`; CodeQL is scheduled weekly |

### Dynamic code analysis

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **dynamic_analysis** | Met | Atheris fuzzing of secret detection, AES-GCM decrypt/history parsing, image preview and config parsing runs for 60 s per target on every PR (required check): https://github.com/khajanchineeraj/clipvault/tree/main/fuzz |
| **dynamic_analysis_unsafe** | N/A | Project is Python (memory-safe); no C/C++ produced by the project |
| **dynamic_analysis_enable_assertions** | Met | Fuzzing and tests run plain CPython without `-O`, so `assert` statements stay on |
| **dynamic_analysis_fixed** | Met | A fuzz crash fails the required CI check, so it is fixed before merge; no open findings |

---

## Owner-only actions (checklist)

Done already: the repository is public, and `main` is protected by the `protect-main` ruleset (PR required, linear history, no force-push, required checks).

Still to do:

1. **Turn on private vulnerability reporting**
   Settings → Advanced Security (or Code security) → Private vulnerability reporting → Enable.
   Then **vulnerability_report_private** is Met.
2. **Create the badge entry** at https://www.bestpractices.dev/: sign in with GitHub, add the project
   (repo URL https://github.com/khajanchineeraj/clipvault), and answer each criterion from this file.
3. **Add the badge to README.md** once bestpractices.dev gives a project id:
   `[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/<ID>/badge)](https://www.bestpractices.dev/projects/<ID>)`
4. **Keep it current**: follow the badge check in docs/RELEASING.md each release, and answer new issues
   so **report_responses** stays Met.

---

## Repo controls already added for Scorecard / trust

- Pinned GitHub Actions to full commit SHAs with version comments  
- Top-level `permissions: read-all` + per-job least privilege  
- `persist-credentials: false` on checkouts  
- CodeQL (weekly + manual)  
- OpenSSF Scorecard workflow (`publish_results: true`, SARIF upload)  
- Dependabot for `github-actions` and `pip`  
- Atheris fuzzing on every PR  
- SECURITY.md reporting + supported versions + timelines  
- docs/RELEASING.md, CONTRIBUTING test/static-analysis policy  
- Reproducible `.deb` (`SOURCE_DATE_EPOCH`, CI double-build)  
- Release signing: GitHub build provenance attestations (Sigstore keyless) for the `.deb` and `SHA256SUMS`, created by `release.yml` as hard gates  
