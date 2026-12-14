"""Tests for scripts/release_provenance.py (release provenance assets)."""

import base64
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "release_provenance.py"
_SPEC = importlib.util.spec_from_file_location("release_provenance", _PATH)
rp = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
_SPEC.loader.exec_module(rp)


def _statement(predicate="https://slsa.dev/provenance/v1", subject=True):
    stmt = {"_type": "https://in-toto.io/Statement/v1", "predicateType": predicate}
    if subject:
        stmt["subject"] = [{"name": "clipvault_1.0.0_all.deb", "digest": {"sha256": "ab"}}]
    return base64.b64encode(json.dumps(stmt).encode()).decode()


def _bundle(**overrides):
    env = {
        "payloadType": "application/vnd.in-toto+json",
        "payload": _statement(),
        "signatures": [{"keyid": "", "sig": "c2ln"}],
    }
    env.update(overrides)
    return {
        "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
        "verificationMaterial": {"certificate": {"rawBytes": "Y2VydA=="}},
        "dsseEnvelope": env,
    }


class TestDsseEnvelope(unittest.TestCase):
    def test_extracts_signed_envelope_only(self):
        env = rp.dsse_envelope(_bundle())
        self.assertEqual(
            env,
            {
                "payloadType": "application/vnd.in-toto+json",
                "payload": _statement(),
                "signatures": [{"keyid": "", "sig": "c2ln"}],
            },
        )

    def test_missing_envelope(self):
        with self.assertRaisesRegex(rp.ProvenanceError, "no dsseEnvelope"):
            rp.dsse_envelope({"messageSignature": {}})

    def test_wrong_payload_type(self):
        with self.assertRaisesRegex(rp.ProvenanceError, "payloadType"):
            rp.dsse_envelope(_bundle(payloadType="text/plain"))

    def test_unsigned_envelope(self):
        for sigs in ([], [{"keyid": "", "sig": ""}], None):
            with self.subTest(sigs=sigs), self.assertRaisesRegex(rp.ProvenanceError, "signature"):
                rp.dsse_envelope(_bundle(signatures=sigs))

    def test_not_slsa_provenance(self):
        bad = _statement(predicate="https://spdx.dev/Document")
        with self.assertRaisesRegex(rp.ProvenanceError, "not SLSA provenance"):
            rp.dsse_envelope(_bundle(payload=bad))

    def test_no_subject(self):
        with self.assertRaisesRegex(rp.ProvenanceError, "no subject"):
            rp.dsse_envelope(_bundle(payload=_statement(subject=False)))

    def test_payload_not_base64_json(self):
        with self.assertRaisesRegex(rp.ProvenanceError, "base64 JSON"):
            rp.dsse_envelope(_bundle(payload="%%%"))


class TestLoadBundle(unittest.TestCase):
    def test_json_and_single_jsonl_line(self):
        b = _bundle()
        self.assertEqual(rp.load_bundle(json.dumps(b, indent=2)), b)
        self.assertEqual(rp.load_bundle(json.dumps(b) + "\n"), b)

    def test_empty(self):
        with self.assertRaisesRegex(rp.ProvenanceError, "empty"):
            rp.load_bundle(" \n")

    def test_several_lines_rejected(self):
        line = json.dumps(_bundle())
        with self.assertRaisesRegex(rp.ProvenanceError, "2 lines"):
            rp.load_bundle(line + "\n" + line + "\n")


class TestMain(unittest.TestCase):
    def test_writes_bundle_and_one_intoto_line(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d, "bundle.jsonl")
            src.write_text(json.dumps(_bundle()), encoding="utf-8")
            sig, intoto = Path(d, "x.sigstore.json"), Path(d, "x.intoto.jsonl")
            rc = rp.main([str(src), "--sigstore", str(sig), "--intoto", str(intoto)])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(sig.read_text(encoding="utf-8")), _bundle())
            lines = intoto.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0]), rp.dsse_envelope(_bundle()))

    def test_bad_bundle_fails_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d, "bundle.json")
            src.write_text(json.dumps({"dsseEnvelope": None}), encoding="utf-8")
            sig, intoto = Path(d, "x.sigstore.json"), Path(d, "x.intoto.jsonl")
            rc = rp.main([str(src), "--sigstore", str(sig), "--intoto", str(intoto)])
            self.assertEqual(rc, 1)
            self.assertFalse(sig.exists())
            self.assertFalse(intoto.exists())

    def test_missing_file_fails(self):
        with tempfile.TemporaryDirectory() as d:
            rc = rp.main(
                [
                    str(Path(d, "nope")),
                    "--sigstore",
                    str(Path(d, "a")),
                    "--intoto",
                    str(Path(d, "b")),
                ]
            )
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
