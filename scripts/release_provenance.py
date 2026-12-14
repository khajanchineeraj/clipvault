#!/usr/bin/env python3
"""Turn a GitHub build-provenance attestation bundle into release assets.

Used by .github/workflows/release.yml after each actions/attest-build-provenance
step. The attestation already lives in GitHub's attestations API; this writes it
as files so the GitHub Release carries it too (OpenSSF Scorecard Signed-Releases
reads release assets):

- ``--sigstore``: the Sigstore bundle, unchanged (``*.sigstore.json``), which
  ``cosign verify-blob-attestation --bundle`` and ``gh attestation verify
  --bundle`` accept.
- ``--intoto``: the signed DSSE envelope as one JSON line (``*.intoto.jsonl``,
  the SLSA provenance file format).

Fails (exit 1) unless the bundle holds a signed in-toto statement with a SLSA
provenance predicate.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

INTOTO_PAYLOAD_TYPE = "application/vnd.in-toto+json"
SLSA_PREDICATE_PREFIX = "https://slsa.dev/provenance/"


class ProvenanceError(ValueError):
    """The bundle is not a signed SLSA provenance attestation."""


def load_bundle(text: str) -> dict:
    """Parse a bundle file: one JSON object, or JSON Lines with exactly one object."""
    stripped = text.strip()
    if not stripped:
        raise ProvenanceError("bundle file is empty")
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        lines = [ln for ln in stripped.splitlines() if ln.strip()]
        if len(lines) != 1:
            raise ProvenanceError(
                f"bundle must hold one JSON object, found {len(lines)} lines"
            ) from None
        return json.loads(lines[0])


def dsse_envelope(bundle: dict) -> dict:
    """Return the bundle's signed DSSE envelope, checked to be SLSA provenance."""
    env = bundle.get("dsseEnvelope")
    if not isinstance(env, dict):
        raise ProvenanceError("bundle has no dsseEnvelope")
    if env.get("payloadType") != INTOTO_PAYLOAD_TYPE:
        raise ProvenanceError(f"unexpected payloadType {env.get('payloadType')!r}")
    sigs = env.get("signatures")
    if (
        not isinstance(sigs, list)
        or not sigs
        or not all(isinstance(s, dict) and s.get("sig") for s in sigs)
    ):
        raise ProvenanceError("dsseEnvelope has no signature")
    try:
        statement = json.loads(base64.b64decode(env["payload"], validate=True))
    except (KeyError, ValueError) as exc:
        raise ProvenanceError(f"payload is not base64 JSON: {exc}") from None
    predicate = statement.get("predicateType", "")
    if not str(predicate).startswith(SLSA_PREDICATE_PREFIX):
        raise ProvenanceError(f"predicateType {predicate!r} is not SLSA provenance")
    if not statement.get("subject"):
        raise ProvenanceError("in-toto statement has no subject")
    return {
        "payloadType": env["payloadType"],
        "payload": env["payload"],
        "signatures": [{"keyid": s.get("keyid", ""), "sig": s["sig"]} for s in sigs],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bundle", type=Path, help="bundle-path from attest-build-provenance")
    ap.add_argument("--sigstore", type=Path, required=True, help="write the bundle here")
    ap.add_argument("--intoto", type=Path, required=True, help="write the DSSE line here")
    args = ap.parse_args(argv)
    try:
        text = args.bundle.read_text(encoding="utf-8")
        envelope = dsse_envelope(load_bundle(text))
    except (OSError, ProvenanceError, json.JSONDecodeError) as exc:
        print(f"ERROR: {args.bundle}: {exc}", file=sys.stderr)
        return 1
    args.sigstore.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    args.intoto.write_text(json.dumps(envelope, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
