# Test plan: Memory-only actions

Sensitive items held only in RAM; pin/delete/mask must not use throwaway `to_dict()` copies.

## Cases

- case: never-written-to-db
  test: tests.test_memory_store.TestMemorySensitiveStore.test_sensitive_never_in_database

- case: wipe-clears
  test: tests.test_memory_store.TestMemorySensitiveStore.test_wipe_clears_memory

- case: remove-wipes
  test: tests.test_memory_store.TestMemorySensitiveStore.test_remove_wipes_entry

- case: pop-for-persist
  test: tests.test_memory_store.TestMemorySensitiveStore.test_pop_for_persist

- case: gui-delete-memory
  smoke: scripts/smoke_gui_clicks.py::delete

- case: gui-pin-memory-dialog-path
  smoke: scripts/smoke_gui_clicks.py::pin_memory

- case: throwaway-dict-does-not-stick
  test: tests.test_memory_store.TestMemorySensitiveStore.test_cycle_mask_override_persists_across_get_all
