## Contributing to ClipVault

Thank you for your interest in contributing to ClipVault! This document provides guidelines for contributing to the project.

### Code of Conduct

- Be respectful and inclusive
- Focus on constructive feedback
- Help maintain a welcoming community
- Security and privacy are paramount

### Core Principles (Non-Negotiable)

Before contributing, understand these foundational principles:

1. **🔒 Security First**: All features must maintain encryption and security
2. **🌐 Offline Only**: No network code, no exceptions
3. **🚫 No AI/ML**: Only deterministic algorithms and rules
4. **🔓 Open Source**: GPL-3.0 licensed, full transparency
5. **Privacy by Design**: User data stays local and encrypted

### How to Contribute

#### Reporting Bugs

1. Check existing issues first
2. Use the bug report template
3. Include:
   - ClipVault version
   - Ubuntu version and desktop environment
   - Steps to reproduce
   - Expected vs actual behavior
   - Relevant logs (`~/.local/share/clipvault/daemon.log`)
4. **Do NOT include sensitive data in bug reports**

#### Suggesting Features

1. Check existing feature requests
2. Explain the use case
3. Consider:
   - Does it maintain offline-only operation?
   - Does it preserve encryption?
   - Does it fit the GNOME design language?
   - Is it broadly useful?

#### Pull Requests

##### Before Starting

1. Open an issue to discuss major changes
2. Check that your idea aligns with core principles
3. Look for existing work-in-progress

##### Development Setup

```bash
# Clone the repository
git clone https://github.com/khajanchineeraj/clipvault.git
cd clipvault

# Install system dependencies (Ubuntu/Debian) — prefer apt over pip for runtime deps
sudo apt install python3 python3-gi python3-gi-cairo python3-cryptography \
                 python3-secretstorage \
                 gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 \
                 gir1.2-ayatanaappindicator3-0.1 adwaita-icon-theme \
                 librsvg2-common wl-clipboard

# Dev/CI only: PyYAML for scripts/check_ui_action_inventory.py; python3-venv for the venv below
sudo apt install python3-yaml python3-venv

# Optional: pip only for CI/dev extras (runtime install.sh/.deb must not use pip).
# Ubuntu's system Python refuses `pip install --user` (externally managed), so use a
# venv that still sees the apt GTK/Keyring bindings:
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
# CI/dev tools, pinned by hash (ruff, bandit, coverage, mutmut, pip-audit; Python 3.11+).
# Edit requirements/ci.in, then regenerate requirements/ci.txt with Python 3.12
# (pip-compile comes from pip-tools: `python3 -m pip install pip-tools` in a separate venv):
#   pip-compile --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url requirements/ci.in
python3 -m pip install --require-hashes -r requirements/ci.txt
# Fuzzing only (atheris, Python 3.12+): requirements/fuzz.in -> requirements/fuzz.txt, same command.
python3 -m pip install --require-hashes -r requirements/fuzz.txt

# Run tests
python3 -m unittest discover tests -v

# Run the app in development
python3 -m clipvault.daemon
```

##### Code Style

- Run `ruff check clipvault tests scripts` and `ruff format` before submitting.


- Follow PEP 8 (Python style guide)
- Use type hints where appropriate
- Write docstrings for all public functions/classes
- Keep functions focused and testable
- Use meaningful variable names

##### Testing Requirements

**Policy (required):** when you add or change major functionality, add or update
automated tests in `tests/` that cover the new behaviour. Full inventory and
gap table: [docs/TESTING.md](docs/TESTING.md).

**Hard-fail CI (required):** any test/smoke/lint/coverage failure must fail CI.
Do not add `continue-on-error` to those jobs/steps; do not wrap test commands in
`|| true`; shell scripts must use `set -euo pipefail`; fail if zero tests are
collected; treat unexpected skips as failures (only `EXPLICIT: …` skips are
allowed — Wayland/X11/GUI suites must run in CI, not skip); fail on Python
tracebacks in smoke logs. The Release workflow (`release.yml`, started by hand
from `main` with a `version` input) first checks the version
(`scripts/release_plan.py`: `MAJOR.MINOR.PATCH`, equal to `pyproject.toml`,
no existing tag, newer than the latest `v*` tag), then `needs:` the reusable
test suite, mutation testing for major/minor releases, and a `.deb` build with
build-provenance attestation, so a release cannot publish if any of them fail.
Each attestation is turned into release assets by
`scripts/release_provenance.py`. It is a structural check: it rejects a bundle
that is not an SLSA provenance DSSE envelope with at least one non-empty `sig`
and writes nothing then, but it does not verify the signature itself (GitHub's
attestation step made it; `gh attestation verify` checks it). The publish job fails
unless both `.sigstore.json` files and the two-line `.intoto.jsonl` exist.
Details: [docs/TESTING.md](docs/TESTING.md).

**Safeguards (required for PRs):**

1. **Every fix needs a test.** `fix:` commits must include a regression that
   fails on the parent tree (`scripts/check_fix_has_regression.py`). Opt out
   only with `Regression-Test: not-applicable` + reason, or PR label
   `skip-fix-regression` for non-behavioural work.
2. **UI actions.** New buttons / menus / shortcuts / tray items → update
   `tests/ui_actions.yaml` and add a real GUI click smoke marker.
3. **Test plans.** Features get a short file under `docs/test-plans/` with
   cases mapped to tests; CI checks the mapping.
4. **Coverage tiers.** Every `clipvault/` module belongs to one tier in
   `tests/coverage_floors.toml` (security / core / ui); a new module must be
   added to a tier. Raise a tier minimum or `.coveragerc` `fail_under` by
   editing it; lowering one needs a stated reason in the PR.
5. **Mutation testing.** Security-critical modules run under mutmut in
   `release.yml` for **major and minor** releases only (patch releases skip
   it; there is no scheduled run) — not on PRs. Survivors ≤ `tests/mutmut_threshold.txt`;
   every survivor must be listed in `tests/mutmut_equivalent_survivors.toml`
   with a reason or killed by a **behavioural** test (no source-literal
   freezes). When a PR changes a security module, run
   `scripts/run_mutmut.sh --changed origin/main` locally: it mutates only the
   changed modules.

- Add unit tests for new features (same PR as the feature when practical)
- Ensure all tests pass before submitting: `./scripts/run_unit_tests.sh`
- Run static analysis locally: `ruff check` / `ruff format` and `bandit -r clipvault -ll`
- Test on actual Ubuntu/GNOME environment when UI/daemon behaviour changes
- Check both X11 and Wayland sessions when clipboard capture changes
  (`./scripts/smoke_x11_clipboard.sh`, `./scripts/smoke_wayland.sh`)
- Verify no network calls are introduced (see `tests/test_no_network.py` and
  `./scripts/smoke_network_isolation.sh`)

##### Commit Guidelines

- Write clear, descriptive commit messages
- Use present tense ("Add feature" not "Added feature")
- Reference issue numbers when applicable
- Keep commits focused and atomic

Example:
```
Add OTP detection to secret patterns (#42)

- Detect 6-8 digit numeric codes
- Add test cases for OTP strings
- Update documentation
```

##### Pull Request Process

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Make your changes
4. Add/update tests
5. Update documentation (README, SECURITY.md if relevant)
6. Ensure all tests pass
7. Commit your changes
8. Push to your fork
9. Open a Pull Request

PR Checklist:
- [ ] Tests pass
- [ ] Code follows style guidelines
- [ ] Documentation updated
- [ ] No network dependencies added
- [ ] Encryption/security maintained
- [ ] Wayland compatibility verified
- [ ] Commits are clean and logical

### Code Areas

#### Easy First Issues

Good for newcomers:
- UI polish and icon improvements
- Additional secret detection patterns
- Documentation improvements
- Test coverage expansion
- Bug fixes with clear reproduction steps

#### Advanced Areas

Requires more context:
- Encryption system changes
- Storage/database schema modifications
- GTK/Wayland integration
- Performance optimization
- Security-critical code

### Commit messages (Conventional Commits)

PR titles and commits since the previous release tag must follow
[Conventional Commits](https://www.conventionalcommits.org/)
(`feat:`, `fix:`, `chore:`, …). CI runs **commitlint** and a semantic PR-title
check (see `.github/workflows/semantic-pr.yml`).

Install the local `commit-msg` hook:

```bash
npm install              # once — @commitlint/* from package.json
pip install pre-commit   # once
pre-commit install --hook-type commit-msg
```

Config: `.pre-commit-config.yaml` runs the same `commitlint` +
`commitlint.config.cjs` rules as CI (not a separate conventional-commit
linter).

### Testing

CI runs on GitHub Actions for every pull request and push to `main`; every
Test suite job is a required check. Plain-language overview of every gate:
[docs/TESTING.md](docs/TESTING.md).

#### Running Tests

```bash
# Unit tests + coverage floor only
./scripts/run_unit_tests.sh

# One module
python3 -m unittest tests.test_storage -v

# Daemon / UI / clipboard smokes (also run in CI; must not skip)
./scripts/smoke_daemon.sh
./scripts/smoke_x11_clipboard.sh
./scripts/smoke_wayland.sh          # needs sway + wl-clipboard
./scripts/smoke_network_isolation.sh
./scripts/smoke_installed_deb.sh    # needs Docker
```

**Hang watchdog:** `run_unit_tests.sh` runs the suite through
`scripts/unittest_watchdog.py`. If no new test starts for
`CLIPVAULT_TEST_TIMEOUT` seconds (default 30), all thread stacks are printed
and the run fails; GUI smokes stop after `GUI_SMOKE_TIMEOUT` seconds (default
60) the same way. Treat a timeout as a failing test: find the hang from the
stack and fix it. Don't raise the limit or re-run to get green.

**Coverage:** gated in CI via `.coveragerc` `fail_under` and per-module tiers
(see [docs/TESTING.md](docs/TESTING.md)). The README coverage percent is kept
honest by `scripts/check_coverage_readme.py`. `gui.py`, `preferences.py`, and
`tray_helper.py` are measured under Xvfb GUI smokes (not omitted). Security
modules require 100% line+branch; core modules ≥90% line; UI/glue modules
≥85% line; overall ≥92% line+branch. Lowering a minimum needs a stated reason.

#### Static analysis and warnings

- **Ruff** — lint + format (`ruff check`, `ruff format --check`); treated as
  required warnings; CI fails on findings.
- **Bandit** — security linter (`bandit -r clipvault -ll`); CI fails on medium+
  findings at the configured level.
- **CodeQL** — GitHub CodeQL for Python on push/PR and weekly
  (`.github/workflows/codeql.yml`).

Address new medium+ findings before merge. Do not disable checks without
justification in the PR.

#### Test Guidelines

- Test both success and error cases
- Use temporary files/databases for tests
- Clean up resources after tests
- Mock external dependencies (Gtk, keyring) when appropriate
- Test encryption/decryption thoroughly
- Verify no network calls in test suite

### Security Contributions

#### Reporting Vulnerabilities

**Do NOT open public issues for security vulnerabilities.**

Use GitHub private vulnerability reporting:
https://github.com/khajanchineeraj/clipvault/security/advisories/new  
Full process and timelines: [SECURITY.md](SECURITY.md).

#### Reporting bugs (non-security)

Use the GitHub issue tracker with the bug template:
https://github.com/khajanchineeraj/clipvault/issues/new/choose

#### Security-Related PRs

- Require extra scrutiny and testing
- May need security review before merge
- Document threat model impact
- Provide test coverage for security features
- Consider backward compatibility carefully

### Documentation

#### What to Document

- New features and options
- Configuration changes
- Breaking changes
- Security implications
- Wayland-specific behavior

#### Where to Document

- **README.md**: User-facing features and setup
- **SECURITY.md**: Threat model, encryption, vulnerability reporting
- **CONTRIBUTING.md**: Development, testing, and contribution process
- **docs/RELEASING.md**: How versions and GitHub Releases are cut
- **Code docstrings**: Implementation details
- **Commit messages**: Why changes were made

### Dependencies

#### Adding Dependencies

**Requires strong justification** because:
- Increases attack surface
- May introduce network capabilities
- Affects offline guarantee
- Increases maintenance burden

Before proposing a new dependency:
1. Can it be implemented with existing deps?
2. Is it actively maintained?
3. Is it security-audited?
4. Does it have network capabilities? (If yes, **rejected**)
5. Is it available in Ubuntu repositories?

#### Acceptable Dependencies

- System libraries (GTK, GLib, etc.)
- Pure Python libraries with no network code
- Cryptography libraries (with justification)
- Testing/development tools (not runtime)

#### Forbidden Dependencies

- Anything with network capabilities
- AI/ML libraries or model files
- Cloud service SDKs
- Analytics or telemetry libraries
- Unmaintained or abandoned packages

### Design Guidelines

#### UI/UX Principles

- Follow GNOME Human Interface Guidelines
- Use libadwaita widgets
- Support both light and dark themes
- Keyboard navigation for all features
- Clear visual feedback for actions
- Respect system font sizes and scaling

#### Accessibility

- Proper ARIA labels
- Keyboard shortcuts documented
- High contrast support
- Screen reader compatibility
- No critical information in color alone

### Release Process

(Maintainers only)

1. Update version in `__init__.py`
2. Update CHANGELOG.md
3. Run full test suite
4. Test install/uninstall scripts
5. Build .deb package (if applicable)
6. Tag release in git
7. Create GitHub release with notes
8. Update documentation

### Community

#### Where to Ask Questions

- GitHub Discussions for general questions
- GitHub Issues for bugs and features
- Matrix/IRC channel (TBD)

#### Getting Help

- Read documentation first
- Search existing issues
- Provide context when asking
- Be patient and respectful

### License

By contributing to ClipVault, you agree that your contributions will be licensed under the GPL-3.0-or-later license.

You certify that:
- You have the right to submit the contribution
- You understand it will be publicly available
- You agree to the GPL-3.0-or-later license terms

### Recognition

Contributors will be recognized in:
- GitHub contributors page
- CHANGELOG.md for significant contributions
- README.md credits section

### Questions?

Open a GitHub Discussion or issue for any questions about contributing.

Thank you for helping make ClipVault better! 🎉
