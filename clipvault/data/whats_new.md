# What's new in ClipVault 0.3.8

### Fixed

- Memory-only eye/mask button persists `mask_override` on the live store (not a throwaway `to_dict()` copy); Auto-hidden icon/tooltip clarifies state and next click
- Release asset refresh uploads files before notes that embed checksums; CI reports record git tree hash

### Added

- Full GPLv3 `LICENSE` text; GUI click smoke (eye/search/pin/delete); generated `docs/TESTS.md` catalog with staleness check; per-test JUnit + coverage XML release artifacts
- Clarified Show everything vs Auto-mask / Always-mask in Preferences
- In-app **What's new** page (menu) plus one-time dismissible notice after a version change; notes bundled offline from CHANGELOG

### Changed

- Coverage floor ratcheted to measured 62%
- Version bump to 0.3.8
