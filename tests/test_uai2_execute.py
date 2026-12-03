import copy
import json
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from cns_composition.providers.protocol import CompletionStatus, ModelRequest

from uai2_bridge import PortableTextProvider
from uai2_contract import ExecutionRequest, ExecutionStatus, FailureCategory
from uai2_execute import (
    NO_RECORD, RECORD_REJECTED, VALIDATOR_ERROR,
    ProvenanceIntegrityError, ProviderConfigurationError, ProviderRegistry,
    UnknownProviderError, UnsupportedRequestError, cns_revision, default_registry, execute,
)

PINNED_COMMIT = "921fbf170dbf4a1014be1a4cda2d92561a7b1b02"
FAKE_KEYS = {
    "GEMINI_API_KEY": "fake-gemini-key-0001",
    "GROQ_API_KEY": "fake-groq-key-0002",
    "CLOUDFLARE_ACCOUNT_ID": "fake-account-0003",
    "CLOUDFLARE_API_TOKEN": "fake-cloudflare-token-0004",
}
MODELS = {"gemini": "gemini-test", "groq": "groq-test", "cloudflare": "@cf/test/model"}
PAYLOADS = {
    "gemini": {"candidates": [{"content": {"parts": [{"text": "OK"}]}, "finishReason": "STOP"}],
               "modelVersion": "gemini-test", "responseId": "gem-1",
               "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1}},
    "groq": {"id": "groq-1", "model": "groq-test",
             "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 3, "completion_tokens": 1}},
    "cloudflare": {"success": True, "result": {"response": "OK"}, "errors": []},
}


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


def request_for(provider, **changes):
    values = dict(model=MODELS[provider], system_instruction="", user_messages=("probe",),
                  max_output_tokens=512, generation_settings={})
    values.update(changes)
    return ExecutionRequest(ModelRequest(**values), provider, correlation_id="corr-1")


class ExecuteThroughDefaultRegistryTests(unittest.TestCase):
    def test_every_default_provider_responds_with_a_validated_record(self):
        for provider in ("gemini", "groq", "cloudflare"):
            with self.subTest(provider=provider), \
                    patch("urllib.request.urlopen", return_value=_Response(PAYLOADS[provider])):
                result = execute(request_for(provider), environ=FAKE_KEYS)
                self.assertIs(result.status, ExecutionStatus.RESPONDED)
                self.assertEqual(result.response.content, "OK")
                self.assertEqual(result.execution_id, result.record["execution_id"])
                self.assertEqual(result.record["outcome"], "success")
                self.assertEqual(result.correlation_id, "corr-1")

    def test_http_429_is_a_returned_rate_limit_failure_with_its_record(self):
        error = urllib.error.HTTPError("https://example.invalid", 429, "limited", {}, None)
        with patch("urllib.request.urlopen", side_effect=error):
            result = execute(request_for("groq"), environ=FAKE_KEYS)
        self.assertIs(result.status, ExecutionStatus.PROVIDER_FAILED)
        self.assertIs(result.failure.category, FailureCategory.RATE_LIMIT)
        self.assertEqual(result.record["outcome"], "failure")
        self.assertEqual(result.execution_id, result.record["execution_id"])

    def test_credentials_never_appear_in_the_result_or_record(self):
        for provider in ("gemini", "groq", "cloudflare"):
            with self.subTest(provider=provider), \
                    patch("urllib.request.urlopen", return_value=_Response(PAYLOADS[provider])):
                result = execute(request_for(provider), environ=FAKE_KEYS)
                serialized = json.dumps(dict(result.record)) + repr(result)
                for secret in FAKE_KEYS.values():
                    self.assertNotIn(secret, serialized)

    def test_the_record_names_the_installed_cns_revision(self):
        with patch("urllib.request.urlopen", return_value=_Response(PAYLOADS["gemini"])):
            result = execute(request_for("gemini"), environ=FAKE_KEYS)
        self.assertEqual(result.record["environment"]["cns_git_head"], cns_revision())

    def test_cns_revision_reports_the_pinned_commit(self):
        self.assertEqual(cns_revision(), PINNED_COMMIT)


class ExecuteRefusesBeforeCallingAProviderTests(unittest.TestCase):
    def test_unknown_provider_raises(self):
        with self.assertRaises(UnknownProviderError):
            execute(ExecutionRequest(request_for("gemini").request, "no-such-provider"),
                    environ=FAKE_KEYS)

    def test_missing_credentials_raise_a_configuration_error_naming_the_setting(self):
        urlopen = MagicMock()
        with patch("urllib.request.urlopen", urlopen), \
                self.assertRaises(ProviderConfigurationError) as caught:
            execute(request_for("gemini"), environ={})
        self.assertIn("GEMINI_API_KEY", str(caught.exception))
        urlopen.assert_not_called()

    def test_a_request_outside_the_profile_is_refused_without_a_provider_call(self):
        urlopen = MagicMock()
        with patch("urllib.request.urlopen", urlopen), self.assertRaises(UnsupportedRequestError):
            execute(request_for("gemini", system_instruction="be brief"), environ=FAKE_KEYS)
        urlopen.assert_not_called()

    def test_a_non_execution_request_is_rejected(self):
        with self.assertRaises(TypeError):
            execute(request_for("gemini").request, environ=FAKE_KEYS)


class ExecuteFailsClosedOnIntegrityTests(unittest.TestCase):
    def test_a_record_that_fails_validation_is_never_returned(self):
        with patch("urllib.request.urlopen", return_value=_Response(PAYLOADS["gemini"])), \
                patch("uai2_execute.validate_record", return_value=["forced failure"]), \
                self.assertRaises(ProvenanceIntegrityError):
            execute(request_for("gemini"), environ=FAKE_KEYS)

    def test_a_failure_record_that_fails_validation_is_never_returned(self):
        error = urllib.error.HTTPError("https://example.invalid", 500, "down", {}, None)
        with patch("urllib.request.urlopen", side_effect=error), \
                patch("uai2_execute.validate_record", return_value=["forced failure"]), \
                self.assertRaises(ProvenanceIntegrityError):
            execute(request_for("cloudflare"), environ=FAKE_KEYS)


def _stub_registry(record):
    """A registry whose provider hands back a response and exactly this record object."""
    stub = MagicMock()
    stub.generate_traced.return_value = (MagicMock(), record)
    registry = ProviderRegistry()
    registry.register("stub", lambda *args: stub)
    return registry


def _stub_request():
    return ExecutionRequest(request_for("gemini").request, "stub")


class ProvenanceIntegrityErrorCarriesTheRejectedCandidateTests(unittest.TestCase):
    def test_a_rejected_success_record_is_carried_with_its_errors(self):
        with patch("urllib.request.urlopen", return_value=_Response(PAYLOADS["gemini"])), \
                patch("uai2_execute.validate_record", return_value=["forced A", "forced B"]), \
                self.assertRaises(ProvenanceIntegrityError) as caught:
            execute(request_for("gemini"), environ=FAKE_KEYS)
        error = caught.exception
        self.assertEqual(error.classification, RECORD_REJECTED)
        self.assertEqual(error.errors, ("forced A", "forced B"))
        self.assertIsNone(error.validator_exception)
        self.assertEqual(error.record["schema"], "uai2.provenance.v1")
        self.assertEqual(error.record["outcome"], "success")
        self.assertIn("forced A", str(error))

    def test_a_rejected_failure_record_is_carried_too(self):
        failure = urllib.error.HTTPError("https://example.invalid", 500, "down", {}, None)
        with patch("urllib.request.urlopen", side_effect=failure), \
                patch("uai2_execute.validate_record", return_value=["forced"]), \
                self.assertRaises(ProvenanceIntegrityError) as caught:
            execute(request_for("cloudflare"), environ=FAKE_KEYS)
        self.assertEqual(caught.exception.classification, RECORD_REJECTED)
        self.assertEqual(caught.exception.record["outcome"], "failure")

    def test_the_carried_record_is_independent_of_the_original_bridge_record(self):
        original = {"execution_id": "stack-exec-" + "c" * 32, "outcome": "success",
                    "stages": {"adapter_invocation": {"notes": ["a", "b"]}}}
        snapshot = copy.deepcopy(original)
        with patch("uai2_execute.validate_record", return_value=["forced"]), \
                self.assertRaises(ProvenanceIntegrityError) as caught:
            execute(_stub_request(), registry=_stub_registry(original), environ={})
        carried = caught.exception.record
        self.assertEqual(carried, snapshot)
        self.assertIsNot(carried, original)
        self.assertIsNot(carried["stages"], original["stages"])
        # Mutate the original, top level and nested, after the exception was raised.
        original["outcome"] = "MUTATED"
        original["extra"] = "added"
        original["stages"]["adapter_invocation"]["notes"].append("c")
        original["stages"]["new_stage"] = {}
        self.assertEqual(caught.exception.record, snapshot)
        self.assertEqual(carried["stages"]["adapter_invocation"]["notes"], ["a", "b"])
        # And the other direction: changing the carried copy leaves the original alone.
        carried["outcome"] = "ALSO_MUTATED"
        self.assertEqual(original["outcome"], "MUTATED")

    def test_the_validator_sees_a_copy_so_it_cannot_alter_the_original_record(self):
        original = {"execution_id": "stack-exec-" + "d" * 32, "stages": {"k": [1]}}
        snapshot = copy.deepcopy(original)

        def meddling_validator(record, prompt=None):
            record["stages"]["k"].append(99)
            record["added_by_validator"] = True
            return ["forced"]
        with patch("uai2_execute.validate_record", meddling_validator), \
                self.assertRaises(ProvenanceIntegrityError):
            execute(_stub_request(), registry=_stub_registry(original), environ={})
        self.assertEqual(original, snapshot)

    def test_no_record_at_all_is_classified_no_record_with_no_candidate(self):
        with self.assertRaises(ProvenanceIntegrityError) as caught:
            execute(_stub_request(), registry=_stub_registry(None), environ={})
        self.assertEqual(caught.exception.classification, NO_RECORD)
        self.assertIsNone(caught.exception.record)
        self.assertEqual(len(caught.exception.errors), 1)

    def test_there_is_no_validation_bypass_parameter(self):
        import inspect
        self.assertEqual(sorted(inspect.signature(execute).parameters), ["environ", "registry", "request"])


class ValidatorOutcomeClassificationTests(unittest.TestCase):
    """RECORD_REJECTED (validation ran and found errors) and VALIDATOR_ERROR
    (the validator raised) are different facts and must stay different."""

    def run_with_validator(self, **patch_kwargs):
        with patch("urllib.request.urlopen", return_value=_Response(PAYLOADS["gemini"])), \
                patch("uai2_execute.validate_record", **patch_kwargs), \
                self.assertRaises(ProvenanceIntegrityError) as caught:
            execute(request_for("gemini"), environ=FAKE_KEYS)
        return caught.exception

    def test_errors_returned_by_a_completed_validation_are_record_rejected(self):
        error = self.run_with_validator(return_value=["bad digest"])
        self.assertEqual(error.classification, RECORD_REJECTED)
        self.assertEqual(error.errors, ("bad digest",))
        self.assertIsNone(error.validator_exception)
        self.assertIsNone(error.__cause__)

    def test_an_exception_raised_by_the_validator_is_validator_error(self):
        error = self.run_with_validator(side_effect=RuntimeError("validator exploded"))
        self.assertEqual(error.classification, VALIDATOR_ERROR)
        self.assertEqual(error.errors, ())
        self.assertIsNotNone(error.record)

    def test_the_two_classifications_are_different_constants_and_outcomes(self):
        rejected = self.run_with_validator(return_value=["bad digest"])
        errored = self.run_with_validator(side_effect=RuntimeError("validator exploded"))
        self.assertNotEqual(RECORD_REJECTED, VALIDATOR_ERROR)
        self.assertNotEqual(rejected.classification, errored.classification)
        self.assertTrue(rejected.errors and not errored.errors)
        self.assertTrue(errored.validator_exception and not rejected.validator_exception)

    def test_validator_error_preserves_exception_type_message_and_traceback(self):
        def defective_validator(record, prompt=None):
            return 1 / 0
        error = self.run_with_validator(side_effect=defective_validator)
        details = error.validator_exception
        self.assertEqual(details["type"], "ZeroDivisionError")
        self.assertEqual(details["message"], "division by zero")
        self.assertIn("Traceback (most recent call last)", details["traceback"])
        self.assertIn("defective_validator", details["traceback"])
        self.assertIn("ZeroDivisionError: division by zero", details["traceback"])
        self.assertIsInstance(error.__cause__, ZeroDivisionError)

    def test_every_kind_of_validator_exception_is_classified_not_swallowed_or_leaked(self):
        for exc in (AttributeError("a"), TypeError("t"), ValueError("v"), KeyError("k"),
                    ZeroDivisionError("z"), NameError("n"), RuntimeError("r")):
            with self.subTest(exception=type(exc).__name__):
                error = self.run_with_validator(side_effect=exc)
                self.assertEqual(error.classification, VALIDATOR_ERROR)
                self.assertEqual(error.validator_exception["type"], type(exc).__name__)

    def test_validator_error_does_not_claim_the_record_is_malformed(self):
        error = self.run_with_validator(side_effect=AttributeError("looks like bad input"))
        text = str(error)
        self.assertIn("does not establish", text)
        self.assertIn("validation did not complete", text)
        self.assertNotIn("failed validation", text)

    def test_a_validator_error_is_still_fail_closed_no_result_is_returned(self):
        with patch("urllib.request.urlopen", return_value=_Response(PAYLOADS["gemini"])), \
                patch("uai2_execute.validate_record", side_effect=RuntimeError("boom")):
            with self.assertRaises(ProvenanceIntegrityError):
                execute(request_for("gemini"), environ=FAKE_KEYS)

    def test_a_real_malformed_record_makes_the_real_validator_raise_and_is_validator_error(self):
        original = {"schema": "uai2.provenance.v1", "execution_id": 12345, "stages": {}, "final": {}}
        with self.assertRaises(ProvenanceIntegrityError) as caught:
            execute(_stub_request(), registry=_stub_registry(original), environ={})
        self.assertEqual(caught.exception.classification, VALIDATOR_ERROR)
        self.assertEqual(caught.exception.validator_exception["type"], "AttributeError")


class ProviderRegistryTests(unittest.TestCase):
    def test_default_registry_has_exactly_the_three_providers(self):
        self.assertEqual(default_registry().names(), ("cloudflare", "gemini", "groq"))

    def test_registration_is_explicit_and_unique(self):
        registry = ProviderRegistry()
        registry.register("fake", lambda *args: None)
        with self.assertRaises(ValueError):
            registry.register("fake", lambda *args: None)
        for bad in ("", " fake", None):
            with self.subTest(bad=bad), self.assertRaises((TypeError, ValueError)):
                registry.register(bad, lambda *args: None)
        with self.assertRaises(TypeError):
            registry.register("other", "not callable")

    def test_a_custom_registered_provider_runs_through_execute(self):
        def build(model, environ, cns_package, cns_git_head):
            return PortableTextProvider(lambda prompt, max_tokens: "fake answer", "fake", model,
                                        cns_package=cns_package, cns_git_head=cns_git_head)
        registry = ProviderRegistry()
        registry.register("fake", build)
        request = ExecutionRequest(request_for("gemini").request, "fake")
        result = execute(request, registry=registry, environ={})
        self.assertIs(result.status, ExecutionStatus.RESPONDED)
        self.assertEqual(result.response.content, "fake answer")
        self.assertIs(result.response.completion_status, CompletionStatus.COMPLETE)


if __name__ == "__main__":
    unittest.main()
