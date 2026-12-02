## Summary

<!-- What does this PR change, and why? -->

## Checklist

- [ ] Tests added/updated for every behaviour change (`fix:` commits need a regression that fails on the parent tree)
- [ ] UI actions touched → `tests/ui_actions.yaml` updated + real GUI click smoke mapped
- [ ] Test plan added/updated under `docs/test-plans/` when shipping a feature
- [ ] `python3 -m unittest discover tests` passes; coverage floors still hold
- [ ] `ruff check clipvault tests scripts` and `bandit -r clipvault -ll` clean
- [ ] No network / AI / telemetry introduced
- [ ] Docs (`TESTING.md` / `RELEASING.md` / `CONTRIBUTING.md` / `CHANGELOG`) updated if gates or user-facing behaviour changed
- [ ] App ID / paths unchanged unless intentional (`io.github.khajanchineeraj.ClipVault`)

### Fix commits

- [ ] Includes a failing-on-base regression **or** commit body has `Regression-Test: not-applicable` with an explicit reason (docs/chore-only mislabeled as `fix:` — prefer `docs:` / `chore:`)

### Labels

- `skip-fix-regression` — same as `Regression-Test: not-applicable` for the PR as a whole (non-behavioural); still document why in the PR body

## Test plan

<!-- How did you verify? Ubuntu version, Wayland/X11, .deb vs source -->
