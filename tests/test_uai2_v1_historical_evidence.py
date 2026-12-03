"""Frozen v1 baseline for the historical UAI-2 provenance records.

These eight records are evidence. This test reads them and never writes. It
pins each file's bytes by SHA-256 and pins how the current validator reads
them, so a later change to the validator or the record format cannot quietly
relabel old evidence. Missing evidence is a failure, not a skip.

The Groq outcome is recorded as it is, not as it should be: both Groq records
fail the prompt-dependent checks against the runner's prompt and pass the
prompt-independent checks. The cause is unresolved.
"""

import hashlib
import json
import unittest
from pathlib import Path

from uai2_provenance_validate import validate_record

EVIDENCE_DIR = Path(__file__).resolve().parent.parent / "evidence"
PROMPT = "UAI-2 provenance probe. Reply with the single word OK."

# filename -> (provider, SHA-256 of the file's bytes as of 2026-11-06)
RECORDS = {
    "uai2-prov-gemini-positive-20261106T214211Z.json":
        ("gemini", "9acd50d94b4e283a409930b18d7248d2c8237ffcf09201a8635bef31dc05bb80"),
    "uai2-prov-gemini-positive-20261106T214226Z.json":
        ("gemini", "23ba10bc768fd6fb148440ad53ade396cc405094c43395a3cbcbb7a22688e816"),
    "uai2-prov-gemini-negative-20261106T214211Z.json":
        ("gemini", "d5fc6d76ff9b75b467ee09099aab08fab7d9c77a1c82dea1fe72174086a4acf0"),
    "uai2-prov-gemini-negative-20261106T214226Z.json":
        ("gemini", "95e80408d25cf03f15f2e096b90e7ef2c57162344d7cc81485d776f4304ff23e"),
    "uai2-prov-cloudflare-positive-20261106T214214Z.json":
        ("cloudflare", "daf6cbfa3a182d884221f9100dfbd51638f60ce27284daf274f826570f9366eb"),
    "uai2-prov-cloudflare-negative-20261106T214214Z.json":
        ("cloudflare", "3cdf7d935033c1fe4b5f36d289a82d9e520471aebb73e2ded729e9e86d02bbbf"),
    "uai2-groq-provenance-20261106T215429Z.json":
        ("groq", "622be6dd5123eb52477832ff009da2fc3370a024c50d1eb603508d706a09e2a4"),
    "uai2-groq-provenance-20261106T215520Z.json":
        ("groq", "43fc72a7f325d3db8ed6730d77bee7ec1db825fce328335c73a9187f5249e6b1"),
}


def _records_for(provider):
    return [name for name, (owner, _digest) in RECORDS.items() if owner == provider]


def _load(name):
    return json.loads((EVIDENCE_DIR / name).read_bytes())


def _passes(name, prompt):
    return validate_record(_load(name), prompt) == []


class HistoricalEvidenceBaselineTests(unittest.TestCase):
    def test_evidence_directory_exists(self):
        self.assertTrue(EVIDENCE_DIR.is_dir(), f"evidence directory missing: {EVIDENCE_DIR}")

    def test_every_frozen_record_exists_with_its_original_bytes(self):
        self.assertEqual(len(RECORDS), 8)
        for name, (_provider, expected) in RECORDS.items():
            path = EVIDENCE_DIR / name
            self.assertTrue(path.is_file(), f"evidence record missing: {path}")
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected, name)

    def test_gemini_four_of_four_validate_with_prompt(self):
        names = _records_for("gemini")
        self.assertEqual(len(names), 4)
        self.assertEqual(sum(_passes(name, PROMPT) for name in names), 4)

    def test_cloudflare_two_of_two_validate_with_prompt(self):
        names = _records_for("cloudflare")
        self.assertEqual(len(names), 2)
        self.assertEqual(sum(_passes(name, PROMPT) for name in names), 2)

    def test_groq_zero_of_two_validate_with_prompt(self):
        names = _records_for("groq")
        self.assertEqual(len(names), 2)
        self.assertEqual(sum(_passes(name, PROMPT) for name in names), 0)

    def test_groq_two_of_two_validate_without_prompt(self):
        names = _records_for("groq")
        self.assertEqual(len(names), 2)
        self.assertEqual(sum(_passes(name, None) for name in names), 2)


if __name__ == "__main__":
    unittest.main()
