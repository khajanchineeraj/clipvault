# Test plan: Eye / mask override

Per-item Auto → Always mask → Always show cycling for disk and memory-only rows.

## Cases

- case: memory-cycle-persists-across-refresh
  test: tests.test_memory_store.TestMemorySensitiveStore.test_cycle_mask_override_persists_across_get_all

- case: memory-set-override
  test: tests.test_memory_store.TestMemorySensitiveStore.test_set_mask_override_and_pinned

- case: gui-eye-click-memory-and-disk
  smoke: scripts/smoke_gui_clicks.py::mask_override

- case: auto-hidden-tooltip
  smoke: scripts/smoke_gui_clicks.py::mask_presentation

- case: show-everything-overrides-always-mask
  test: tests.test_secrets.TestSecretDetectorTable.test_show_everything_overrides_always_mask

- case: always-show-override
  test: tests.test_secrets.TestSecretDetectorTable.test_mask_override_always_show
