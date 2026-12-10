# OpenSSF Best Practices — Passing criteria answers

Reference: [FLOSS Best Practices Criteria (Passing)](https://www.bestpractices.dev/en/criteria/0)

Project: [github.com/khajanchineeraj/clipvault](https://github.com/khajanchineeraj/clipvault)

Use this file when filling the [Best Practices badge questionnaire](https://www.bestpractices.dev/).
Statuses: **Met** / **Unmet** / **N/A**. Items marked **OWNER** need maintainer action outside this PR (settings or badge site).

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
| **repo_public** | Unmet (**OWNER**) | Repository must be **public** for a public badge. Currently may be private — Settings → General → Change visibility. URL once public: https://github.com/khajanchineeraj/clipvault |
| **repo_track** | Met | Git history on GitHub |
| **repo_interim** | Met | Full development history on `main`, not release-only tarballs |
| **repo_distributed** | Met | Git |

### Unique version numbering

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **version_unique** | Met | e.g. `0.1.0` / tag `v0.1.0` |
| **version_semver** | Met | Semantic Versioning documented in https://github.com/khajanchineeraj/clipvault/blob/main/docs/RELEASING.md |
| **version_tags** | Met | Annotated git tags `v*`; https://github.com/khajanchineeraj/clipvault/releases |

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
| **report_responses** | Unmet (**OWNER** / time) | Project is new; respond to a majority of bug reports over the next 2–12 months |
| **enhancement_responses** | Unmet (**OWNER** / time) | Same — respond to >50% of enhancement requests over 2–12 months |
| **report_archive** | Met | https://github.com/khajanchineeraj/clipvault/issues |

### Vulnerability report process

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **vulnerability_report_process** | Met | https://github.com/khajanchineeraj/clipvault/blob/main/SECURITY.md |
| **vulnerability_report_private** | Met / **OWNER** | Process points to GitHub private vulnerability reporting: https://github.com/khajanchineeraj/clipvault/security/advisories/new — **Owner must enable** “Private vulnerability reporting” under Settings → Code security |
| **vulnerability_report_response** | N/A (until reports exist) | Policy commits to ≤14 days initial response (SECURITY.md); mark Met after first timely response |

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
| **test** | Met | `python3 -m unittest discover tests`; documented in README + CONTRIBUTING; CI: `.github/workflows/ci.yml` |
| **test_invocation** | Met | Standard `unittest` discovery |
| **test_most** | Met (partial / suggested) | Core crypto/storage/secrets/lock/panic/tray covered; coverage guidance in CONTRIBUTING |
| **test_continuous_integration** | Met | GitHub Actions CI on push/PR |

### New functionality testing

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **test_policy** | Met | CONTRIBUTING “Testing Requirements” policy |
| **tests_are_added** | Met | Recent features shipped with tests under `tests/` (e.g. tray, app id, secrets) |
| **tests_documented_added** | Met | Documented in CONTRIBUTING + PR template checklist |

### Warning flags

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **warnings** | Met | Ruff + Bandit in CI (`.github/workflows/ci.yml`) |
| **warnings_fixed** | Met | CI fails on ruff/bandit findings; required clean before merge |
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
| **crypto_call** | Met | Uses `cryptography` / Argon2 (or scrypt fallback); no home-grown ciphers |
| **crypto_floss** | Met | FLOSS libraries |
| **crypto_keylength** | Met | AES-256; 256-bit keys |
| **crypto_working** | Met | No broken defaults (no MD5/DES/RC4 for security mechanisms) |
| **crypto_weaknesses** | Met | AES-GCM; SHA-256 only for content hashes / dedupe (not as a password KDF) |
| **crypto_pfs** | N/A | No network key-agreement / session protocol |
| **crypto_password_storage** | Met | App-lock PIN uses Argon2id (apt `python3-argon2`) with scrypt fallback (`clipvault/lock.py`) |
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
| **static_analysis** | Met | Ruff, Bandit, CodeQL (`.github/workflows/codeql.yml`) |
| **static_analysis_common_vulnerabilities** | Met | Bandit + CodeQL security queries |
| **static_analysis_fixed** | Met | Policy: fix medium+ before merge / timely after confirmation |
| **static_analysis_often** | Met | On every push/PR (+ weekly CodeQL) |

### Dynamic code analysis

| ID | Status | Justification / URL |
|----|--------|---------------------|
| **dynamic_analysis** | Unmet (suggested) | No dedicated fuzzer/dynamic analyzer yet; unittest is not full dynamic analysis. Optional future work. |
| **dynamic_analysis_unsafe** | N/A | Project is Python (memory-safe); no C/C++ produced by the project |
| **dynamic_analysis_enable_assertions** | N/A / Unmet | N/A for production Python packaging; tests assert behaviour |
| **dynamic_analysis_fixed** | N/A | No dynamic-analysis findings yet |

---

## Owner-only actions (checklist)

Complete these in GitHub / bestpractices.dev after this PR lands:

1. **Make the repository public** (required for public Scorecard badge API, `publish_results: true`, and a public Best Practices badge).  
   Settings → General → Danger Zone → Change repository visibility.  
   Until then, Scorecard may fail with “Resource not accessible by integration” unless you add a PAT.
2. **Enable Code scanning** (Settings → Code security → CodeQL / Code scanning) so CodeQL and Scorecard SARIF uploads succeed. On private repos this may require GitHub Advanced Security depending on the plan.
3. **Enable private vulnerability reporting**  
   Settings → Code security and analysis → Private vulnerability reporting.
4. **(Optional while private)** Create a classic PAT with `repo` scope named `SCORECARD_TOKEN` and add it as a repository secret so Scorecard can read private commit history.
5. **Branch protection on `main`** (helps Scorecard *Branch-Protection*):  
   - Require pull request before merging (optional for solo, but Scorecard likes it)  
   - Require status checks: `CI`, CodeQL  
   - Restrict force-pushes  
   - Require linear history optional
6. **Submit / update the badge** at https://www.bestpractices.dev/ using this document’s URLs.  
7. **Confirm Scorecard results** publish at  
   https://scorecard.dev/viewer/?uri=github.com/khajanchineeraj/clipvault  
   (needs public repo + a successful Scorecard workflow).
8. **Respond to issues** over time so `report_responses` / `enhancement_responses` become Met.

---

## Repo controls already added for Scorecard / trust

- Pinned GitHub Actions to full commit SHAs with version comments  
- Top-level `permissions: read-all` + per-job least privilege  
- `persist-credentials: false` on checkouts  
- CodeQL (push/PR/weekly)  
- OpenSSF Scorecard workflow (`publish_results: true`, SARIF upload)  
- Dependabot for `github-actions` and `pip`  
- SECURITY.md reporting + supported versions + timelines  
- docs/RELEASING.md, CONTRIBUTING test/static-analysis policy  
- Reproducible `.deb` (`SOURCE_DATE_EPOCH`, CI double-build)  
- Release signing: GitHub build provenance attestations (Sigstore keyless) for the `.deb` and `SHA256SUMS`, created by `release.yml` as hard gates  
