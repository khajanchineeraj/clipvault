# ClipVault fuzzing (Atheris)

Dev-only harnesses for OpenSSF Scorecard’s Fuzzing check (`import atheris` in `*.py`).

| Target | Exercises |
|--------|-----------|
| `fuzz_secrets.py` | Password / secret detector + masking heuristics |
| `fuzz_crypto_storage.py` | AES-GCM decrypt + encrypted history row parse |
| `fuzz_image.py` | Malformed / huge PNG & JPEG bytes via image preview |
| `fuzz_config.py` | `config.json` load / preference coercion |

## Run locally

```bash
pip install --require-hashes -r requirements/ci.txt
./scripts/run_fuzz.sh          # 60s per target (CI default)
./scripts/run_fuzz.sh 15       # shorter
```

Seed corpus: `fuzz/corpus/<target>/`. Crashes fail the script (non-zero exit).
Not shipped in the `.deb`.
