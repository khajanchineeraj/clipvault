# ClipVault fuzzing (Atheris)

Dev-only harnesses for OpenSSF Scorecard’s Fuzzing check (`import atheris` in `*.py`).

| Target | Exercises |
|--------|-----------|
| `fuzz_secrets.py` | Password / secret detector + masking heuristics |
| `fuzz_crypto_storage.py` | AES-GCM decrypt + encrypted history row parse |
| `fuzz_image.py` | Malformed / huge PNG & JPEG bytes via image preview |
| `fuzz_config.py` | `config.json` load / preference coercion |

## Run locally

Needs Python 3.12+ (Atheris 3.x ships wheels only for CPython 3.12 and newer)
and the GTK Python bindings from apt, visible to the `python3` that
`run_fuzz.sh` uses (the system interpreter, or a venv made with
`--system-site-packages`): `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`,
`gir1.2-gdkpixbuf-2.0`, plus `python3-venv` for the venv below. `run_fuzz.sh` runs `fuzz_image.py` under `xvfb-run` when it is installed.

```bash
python3 -m venv --system-site-packages .venv && . .venv/bin/activate
python3 -m pip install --require-hashes -r requirements/ci.txt -r requirements/fuzz.txt
./scripts/run_fuzz.sh          # 60s per target (CI default)
./scripts/run_fuzz.sh 15       # shorter
```

Seed corpus: `fuzz/corpus/<target>/`. Crashes fail the script (non-zero exit).
Not shipped in the `.deb`.
