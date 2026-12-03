"""The live runner, exercised with mocked HTTP only. No provider is called.

EVIDENCE_DIR and REJECTED_DIR are redirected to temporary directories, so no
test writes into the real evidence/ or rejected/ directories, and credentials
are fake. Socket connection functions are patched to fail, so any attempt to
reach the network fails the test.
"""

import json
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import uai2_live_provenance as runner
from uai2_execute import cns_revision
from uai2_provenance_validate import validate_record

FAKE_ENV = {
    "GEMINI_API_KEY": "fake-gemini-key-0001",
    "GROQ_API_KEY": "fake-groq-key-0002",
    "CLOUDFLARE_ACCOUNT_ID": "fake-account-0003",
    "CLOUDFLARE_API_TOKEN": "fake-cloudflare-token-0004",
}
GEMINI_OK = {"candidates": [{"content": {"parts": [{"text": "OK"}]}, "finishReason": "STOP"}],
             "modelVersion": "gemini-3.1-flash-lite", "responseId": "gem-1",
             "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1}}


class _Response:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()
        self.status = 200
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=-1):
        return self._body if limit < 0 else self._body[:limit]


class _FakeClock:
    """Stands in for runner.datetime. now() returns the current fake time."""

    def __init__(self, start):
        self.current = start

    def now(self, tz=None):
        return self.current

    def advance(self, seconds):
        self.current += timedelta(seconds=seconds)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.rejected_dir = self.dir / "rejected"      # a sibling of evidence, as in the repo
        self.evidence_dir = self.dir / "evidence"
        self.evidence_dir.mkdir()
        for target, value in (("EVIDENCE_DIR", self.evidence_dir), ("REJECTED_DIR", self.rejected_dir)):
            patcher = patch.object(runner, target, str(value))
            patcher.start()
            self.addCleanup(patcher.stop)
        for target in ("socket.create_connection", "socket.socket.connect"):
            patcher = patch(target, side_effect=AssertionError("network access attempted"))
            patcher.start()
            self.addCleanup(patcher.stop)

    def written(self):
        return sorted(self.evidence_dir.glob("*.json"))

    def quarantined(self):
        return sorted(self.rejected_dir.glob("*.json")) if self.rejected_dir.exists() else []

    def test_positive_run_writes_one_valid_record_naming_the_installed_cns_revision(self):
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)):
            self.assertTrue(runner.run_once("gemini", "positive", FAKE_ENV))
        files = self.written()
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].name.startswith("uai2-prov-gemini-positive-"))
        record = json.loads(files[0].read_text())
        self.assertEqual(record["outcome"], "success")
        self.assertEqual(validate_record(record, prompt=runner.PROMPT), [])
        self.assertEqual(record["environment"]["cns_git_head"], cns_revision())

    def test_negative_run_writes_a_valid_failure_record_using_the_invalid_key(self):
        error = urllib.error.HTTPError("https://example.invalid", 401, "denied", {}, None)
        urlopen = MagicMock(side_effect=error)
        with patch("urllib.request.urlopen", urlopen):
            self.assertTrue(runner.run_once("groq", "negative", FAKE_ENV))
        record = json.loads(self.written()[0].read_text())
        self.assertEqual(record["outcome"], "failure")
        self.assertEqual(record["error_category"], "authentication")
        sent = urlopen.call_args[0][0]
        self.assertIn(runner.INVALID_KEY, sent.get_header("Authorization"))
        self.assertNotIn(FAKE_ENV["GROQ_API_KEY"], sent.get_header("Authorization"))

    def test_no_credential_appears_in_any_written_record(self):
        for name in ("gemini", "cloudflare"):
            payload = GEMINI_OK if name == "gemini" else {
                "success": True, "result": {"response": "OK"}, "errors": []}
            with patch("urllib.request.urlopen", return_value=_Response(payload)):
                runner.run_once(name, "positive", FAKE_ENV)
        text = "".join(path.read_text() for path in self.written())
        for secret in FAKE_ENV.values():
            self.assertNotIn(secret, text)

    def test_a_valid_provider_failure_is_preserved_in_evidence_not_quarantined(self):
        error = urllib.error.HTTPError("https://example.invalid", 500, "down", {}, None)
        with patch("urllib.request.urlopen", side_effect=error):
            self.assertTrue(runner.run_once("cloudflare", "positive", FAKE_ENV))
        files = self.written()
        self.assertEqual(len(files), 1)
        record = json.loads(files[0].read_text())
        self.assertEqual(record["outcome"], "failure")
        self.assertEqual(record["schema"], "uai2.provenance.v1")
        self.assertEqual(validate_record(record, prompt=runner.PROMPT), [])
        self.assertEqual(self.quarantined(), [])

    def test_invalid_provenance_is_quarantined_and_never_enters_evidence(self):
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch("uai2_execute.validate_record", return_value=["forced failure A", "forced failure B"]):
            self.assertFalse(runner.run_once("gemini", "positive", FAKE_ENV))
        self.assertEqual(self.written(), [])
        self.assertEqual(list(self.evidence_dir.iterdir()), [])
        self.assertEqual(len(self.quarantined()), 1)

    def test_a_rejected_artifact_is_marked_untrusted_and_is_not_a_valid_record(self):
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch("uai2_execute.validate_record", return_value=["forced failure"]):
            runner.run_once("gemini", "positive", FAKE_ENV)
        path = self.quarantined()[0]
        self.assertIn("RECORD_REJECTED", path.name)
        artifact = json.loads(path.read_text())
        self.assertEqual(artifact["status"], "RECORD_REJECTED")
        self.assertEqual(artifact["trust"], "UNTRUSTED")
        self.assertIn("not valid execution evidence", artifact["notice"])
        self.assertNotIn("schema", artifact)
        self.assertNotEqual(validate_record(artifact), [])

    def test_a_rejected_artifact_retains_enough_to_diagnose_the_failure(self):
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch("uai2_execute.validate_record", return_value=["forced failure A", "forced failure B"]):
            runner.run_once("gemini", "negative", FAKE_ENV)
        artifact = json.loads(self.quarantined()[0].read_text())
        self.assertEqual(artifact["validation_errors"], ["forced failure A", "forced failure B"])
        self.assertEqual((artifact["provider"], artifact["mode"]), ("gemini", "negative"))
        self.assertIn("forced failure A", artifact["failure"])
        self.assertIn("rejected_at_utc", artifact)
        candidate = artifact["candidate_record"]
        self.assertEqual(candidate["schema"], "uai2.provenance.v1")
        self.assertTrue(candidate["execution_id"].startswith("stack-exec-"))
        self.assertEqual(candidate["environment"]["cns_git_head"], cns_revision())
        self.assertIn("adapter_invocation", candidate["stages"])

    def test_the_real_validator_failure_is_quarantined_with_its_real_errors(self):
        original = runner.execute

        def tampered_execute(request, **kwargs):
            real_validate = __import__("uai2_execute").validate_record

            def tamper(record, prompt=None):
                record["stages"]["normalized_response"]["fields"]["content"] = "TAMPERED"
                return real_validate(record, prompt=prompt)
            with patch("uai2_execute.validate_record", tamper):
                return original(request, **kwargs)

        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch.object(runner, "execute", tampered_execute):
            self.assertFalse(runner.run_once("gemini", "positive", FAKE_ENV))
        self.assertEqual(self.written(), [])
        artifact = json.loads(self.quarantined()[0].read_text())
        self.assertTrue(any("record_sha256" in e for e in artifact["validation_errors"]))
        self.assertEqual(artifact["candidate_record"]["stages"]["normalized_response"]["fields"]["content"],
                         "TAMPERED")

    def test_record_rejected_and_validator_error_are_quarantined_differently(self):
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)):
            with patch("uai2_execute.validate_record", return_value=["bad digest"]):
                self.assertFalse(runner.run_once("gemini", "positive", FAKE_ENV))
            with patch("uai2_execute.validate_record", side_effect=RuntimeError("validator exploded")):
                self.assertFalse(runner.run_once("gemini", "negative", FAKE_ENV))
        self.assertEqual(self.written(), [])
        by_status = {json.loads(p.read_text())["status"]: (p, json.loads(p.read_text()))
                     for p in self.quarantined()}
        self.assertEqual(set(by_status), {"RECORD_REJECTED", "VALIDATOR_ERROR"})
        rejected_path, rejected = by_status["RECORD_REJECTED"]
        errored_path, errored = by_status["VALIDATOR_ERROR"]
        self.assertIn("RECORD_REJECTED", rejected_path.name)
        self.assertIn("VALIDATOR_ERROR", errored_path.name)
        self.assertEqual(rejected["validation_errors"], ["bad digest"])
        self.assertIsNone(rejected["validator_exception"])
        self.assertEqual(errored["validation_errors"], [])
        self.assertIsNotNone(errored["validator_exception"])
        self.assertNotEqual(rejected["notice"], errored["notice"])

    def test_validator_error_artifact_preserves_type_message_and_traceback(self):
        def defective(record, prompt=None):
            return 1 / 0
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch("uai2_execute.validate_record", side_effect=defective):
            self.assertFalse(runner.run_once("gemini", "positive", FAKE_ENV))
        artifact = json.loads(self.quarantined()[0].read_text())
        self.assertEqual(artifact["status"], "VALIDATOR_ERROR")
        details = artifact["validator_exception"]
        self.assertEqual((details["type"], details["message"]), ("ZeroDivisionError", "division by zero"))
        self.assertIn("Traceback (most recent call last)", details["traceback"])
        self.assertIn("defective", details["traceback"])
        self.assertEqual(artifact["candidate_record"]["schema"], "uai2.provenance.v1")

    def test_validator_error_artifact_does_not_claim_the_record_is_malformed_or_valid(self):
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch("uai2_execute.validate_record", side_effect=AttributeError("looks like bad input")):
            runner.run_once("gemini", "positive", FAKE_ENV)
        artifact = json.loads(self.quarantined()[0].read_text())
        self.assertIn("does not establish", artifact["notice"])
        self.assertIn("UNVERIFIED", artifact["notice"])
        self.assertIn("does not establish", artifact["failure"])
        self.assertEqual(artifact["trust"], "UNTRUSTED")
        self.assertNotIn("schema", artifact)

    def test_both_classifications_stay_out_of_evidence_and_the_run_reports_failure(self):
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)):
            for validator in ({"return_value": ["bad"]}, {"side_effect": RuntimeError("boom")}):
                with patch("uai2_execute.validate_record", **validator):
                    self.assertFalse(runner.run_once("gemini", "positive", FAKE_ENV))
        self.assertEqual(list(self.evidence_dir.iterdir()), [])

    def test_the_file_timestamp_is_taken_after_execution_completes(self):
        clock = _FakeClock(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc))
        real_execute = runner.execute
        order = []

        def slow_execute(request, **kwargs):
            order.append("execute-start")
            clock.advance(7)                   # the provider call takes seven seconds
            result = real_execute(request, **kwargs)
            order.append("execute-end")
            return result

        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch.object(runner, "execute", slow_execute), patch.object(runner, "datetime", clock):
            self.assertTrue(runner.run_once("gemini", "positive", FAKE_ENV))
        self.assertEqual(order, ["execute-start", "execute-end"])
        name = self.written()[0].name
        self.assertIn("20260101T120007Z", name)       # completion time
        self.assertNotIn("T120000Z", name)            # not the start time

    def test_a_quarantined_artifact_timestamp_is_also_taken_after_execution_completes(self):
        clock = _FakeClock(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc))
        real_execute = runner.execute

        def slow_execute(request, **kwargs):
            clock.advance(11)
            return real_execute(request, **kwargs)

        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch("uai2_execute.validate_record", return_value=["forced"]), \
                patch.object(runner, "execute", slow_execute), patch.object(runner, "datetime", clock):
            self.assertFalse(runner.run_once("gemini", "positive", FAKE_ENV))
        name = self.quarantined()[0].name
        self.assertIn("20260101T120011Z", name)
        self.assertNotIn("T120000Z", name)

    def test_quarantine_refuses_to_write_inside_evidence(self):
        for bad in (self.evidence_dir, self.evidence_dir / "rejected"):
            with self.subTest(rejected_dir=str(bad)), patch.object(runner, "REJECTED_DIR", str(bad)), \
                    patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                    patch("uai2_execute.validate_record", return_value=["forced failure"]):
                with self.assertRaises(RuntimeError):
                    runner.run_once("gemini", "positive", FAKE_ENV)
        self.assertEqual(list(self.evidence_dir.rglob("*")), [])

    def test_the_runner_does_not_validate_a_second_time(self):
        calls = []
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch("uai2_execute.validate_record",
                      side_effect=lambda record, prompt=None: calls.append(prompt) or []):
            self.assertTrue(runner.run_once("gemini", "positive", FAKE_ENV))
        self.assertEqual(calls, [runner.PROMPT])
        self.assertFalse(hasattr(runner, "validate_record"))

    def test_main_reports_failure_when_a_record_is_quarantined(self):
        with patch.object(runner, "credentials", return_value=FAKE_ENV), \
                patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)), \
                patch("uai2_execute.validate_record", return_value=["forced failure"]):
            self.assertEqual(runner.main(["runner", "gemini"]), 1)
        self.assertEqual(self.written(), [])
        self.assertEqual(len(self.quarantined()), 2)       # positive and negative both rejected

    def test_a_provider_without_credentials_is_skipped_without_any_call(self):
        urlopen = MagicMock()
        with patch.object(runner, "credentials", return_value={}), \
                patch("urllib.request.urlopen", urlopen):
            self.assertEqual(runner.main(["runner", "gemini", "groq", "cloudflare"]), 0)
        urlopen.assert_not_called()
        self.assertEqual(self.written(), [])

    def test_existing_records_are_never_overwritten(self):
        with patch("urllib.request.urlopen", return_value=_Response(GEMINI_OK)):
            runner.run_once("gemini", "positive", FAKE_ENV)
            first = self.written()[0]
            before = first.read_bytes()
            with patch.object(runner, "datetime") as clock:
                clock.now.return_value = __import__("datetime").datetime.strptime(
                    first.stem.rsplit("-", 1)[1], "%Y%m%dT%H%M%SZ")
                with self.assertRaises(FileExistsError):
                    runner.run_once("gemini", "positive", FAKE_ENV)
        self.assertEqual(first.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
