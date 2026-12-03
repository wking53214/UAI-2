import hashlib
import json
import os
import random
import tempfile
import threading
import time
import unittest

from cns_composition.providers.protocol import CompletionStatus, ModelRequest, ModelResponse
from uai2_bridge import PortableTextProvider, ProviderExecutionError, ProviderResult
from uai2_cloudflare import CloudflareAdapter
from uai2_gemini import GeminiAdapter, GeminiExecutionEvidence
from uai2_groq import GroqAdapter
from uai2_provenance import write_record
from uai2_provenance_validate import validate_record

MODEL = "gemini-test-model"
PROVIDER = "google-gemini"


def request_for(prompt):
    return ModelRequest(
        model=MODEL,
        system_instruction="",
        user_messages=(prompt,),
        max_output_tokens=512,
        generation_settings={},
    )


def wire_digest(prompt):
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"maxOutputTokens": 512}}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def evidence_for(prompt, *, raw=True, outcome="success", error=None, http_status=None):
    return GeminiExecutionEvidence(
        PROVIDER, MODEL, MODEL, wire_digest(prompt),
        hashlib.sha256(("raw:" + prompt).encode()).hexdigest() if raw else None,
        3, "STOP" if outcome == "success" else "ERROR", "native-" + prompt,
        outcome, error, http_status,
    )


def success_callable(prompt, max_tokens):
    return ProviderResult(
        content="answer:" + prompt,
        provider=PROVIDER,
        model=MODEL,
        completion_status=CompletionStatus.COMPLETE,
        request_id="native-" + prompt,
        adapter_evidence=evidence_for(prompt),
    )


class ProvenanceRecordTests(unittest.TestCase):
    def provider(self, complete):
        return PortableTextProvider(complete, PROVIDER, MODEL, cns_package="test", cns_git_head="0")

    def test_success_record_links_every_stage_and_validates(self):
        response, record = self.provider(success_callable).generate_traced(request_for("alpha"))
        self.assertIsInstance(response, ModelResponse)
        self.assertEqual(record["outcome"], "success")
        self.assertEqual(validate_record(record, prompt="alpha"), [])
        self.assertEqual(record["stages"]["normalized_response"]["fields"]["content"], "answer:alpha")

    def test_generate_still_returns_only_the_model_response(self):
        response = self.provider(success_callable).generate(request_for("beta"))
        self.assertIsInstance(response, ModelResponse)
        self.assertEqual(response.content, "answer:beta")

    def test_failure_with_evidence_is_recorded_as_failure_not_unavailable(self):
        def failing(prompt, max_tokens):
            error = ProviderExecutionError("rate_limit", "rate limited")
            error.adapter_evidence = evidence_for(prompt, raw=False, outcome="failure",
                                                  error="rate_limit", http_status=429)
            raise error

        with self.assertRaises(ProviderExecutionError) as caught:
            self.provider(failing).generate_traced(request_for("gamma"))
        record = caught.exception.provenance
        inv = record["stages"]["adapter_invocation"]
        self.assertEqual(record["outcome"], "failure")
        self.assertEqual(inv["evidence_state"], "present")
        self.assertEqual(inv["outcome"], "failure")
        self.assertEqual(inv["http_status"], 429)
        self.assertEqual(inv["raw_response"], {"state": "unavailable", "sha256": None})
        self.assertEqual(record["stages"]["normalized_response"]["state"], "not_produced")
        self.assertEqual(validate_record(record, prompt="gamma"), [])

    def test_missing_adapter_evidence_is_unavailable_not_failed(self):
        def silent(prompt, max_tokens):
            raise ProviderExecutionError("connection_error", "connection failed")

        with self.assertRaises(ProviderExecutionError) as caught:
            self.provider(silent).generate_traced(request_for("delta"))
        inv = caught.exception.provenance["stages"]["adapter_invocation"]
        self.assertEqual(inv["evidence_state"], "unavailable")
        self.assertEqual(inv["outcome"], "unavailable")
        self.assertIsNone(inv["wire_request_sha256"])
        self.assertEqual(validate_record(caught.exception.provenance, prompt="delta"), [])

    def test_raw_response_is_not_claimed_when_not_captured(self):
        def no_raw(prompt, max_tokens):
            return ProviderResult(
                content="answer:" + prompt, provider=PROVIDER, model=MODEL,
                completion_status=CompletionStatus.COMPLETE,
                adapter_evidence=evidence_for(prompt, raw=False),
            )

        _response, record = self.provider(no_raw).generate_traced(request_for("epsilon"))
        self.assertEqual(record["stages"]["adapter_invocation"]["raw_response"],
                         {"state": "unavailable", "sha256": None})
        self.assertEqual(validate_record(record, prompt="epsilon"), [])

    def test_identity_mismatch_keeps_the_adapter_evidence(self):
        def wrong_identity(prompt, max_tokens):
            return ProviderResult(
                content="x", provider="other", model=MODEL,
                completion_status=CompletionStatus.COMPLETE,
                adapter_evidence=evidence_for(prompt),
            )

        with self.assertRaises(ProviderExecutionError) as caught:
            self.provider(wrong_identity).generate_traced(request_for("zeta"))
        record = caught.exception.provenance
        self.assertEqual(caught.exception.category, "identity_mismatch")
        self.assertEqual(record["stages"]["adapter_invocation"]["evidence_state"], "present")
        self.assertEqual(validate_record(record, prompt="zeta"), [])

    def test_concurrent_calls_cannot_cross_link(self):
        results = []
        lock = threading.Lock()
        provider = self.provider(lambda prompt, max_tokens: (time.sleep(random.random() / 500), success_callable(prompt, max_tokens))[1])

        def run(index):
            prompt = f"prompt-{index}"
            _response, record = provider.generate_traced(request_for(prompt))
            with lock:
                results.append((prompt, record))

        threads = [threading.Thread(target=run, args=(i,)) for i in range(64)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(len(results), 64)
        execution_ids = [record["execution_id"] for _prompt, record in results]
        self.assertEqual(len(set(execution_ids)), 64)
        for prompt, record in results:
            self.assertEqual(validate_record(record, prompt=prompt), [], prompt)
            self.assertEqual(record["stages"]["normalized_response"]["fields"]["content"], "answer:" + prompt)
            own_ids = {record["execution_id"], record["stages"]["request"]["stage_id"],
                       record["stages"]["adapter_invocation"]["stage_id"]}
            others = [other for other in execution_ids if other != record["execution_id"]]
            self.assertFalse(any(other in json.dumps(record) for other in others))
            self.assertEqual(len(own_ids), 3)

    def test_adapters_hold_no_shared_evidence_state(self):
        for adapter in (GeminiAdapter("k", MODEL), GroqAdapter("k", MODEL),
                        CloudflareAdapter("acct", "tok", MODEL)):
            self.assertFalse(hasattr(adapter, "last_evidence"), type(adapter).__name__)

    def test_records_are_write_once(self):
        _response, record = self.provider(success_callable).generate_traced(request_for("eta"))
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "record.json")
            write_record(path, record)
            with self.assertRaises(FileExistsError):
                write_record(path, record)

    def test_validator_detects_tampering(self):
        _response, record = self.provider(success_callable).generate_traced(request_for("theta"))
        tampered = json.loads(json.dumps(record))
        tampered["stages"]["normalized_response"]["fields"]["content"] = "changed"
        self.assertTrue(validate_record(tampered, prompt="theta"))

        relinked = json.loads(json.dumps(record))
        relinked["stages"]["adapter_invocation"]["execution_id"] = "stack-exec-other"
        self.assertTrue(validate_record(relinked, prompt="theta"))

    def test_validator_rejects_wrong_prompt(self):
        _response, record = self.provider(success_callable).generate_traced(request_for("iota"))
        self.assertTrue(validate_record(record, prompt="not-iota"))


if __name__ == "__main__":
    unittest.main()
