import unittest

from cns_composition.providers.protocol import CompletionStatus, ModelRequest, ModelResponse

from uai2_contract import (
    ExecutionFailure, ExecutionRequest, ExecutionResult, ExecutionStatus, FailureCategory,
    failure_category, result_from_failure, result_from_response,
)

EXEC_ID = "stack-exec-" + "a" * 32


def model_request(**changes):
    values = dict(model="m", system_instruction="", user_messages=("hello",),
                  max_output_tokens=512, generation_settings={})
    values.update(changes)
    return ModelRequest(**values)


def model_response(content="answer"):
    return ModelResponse(content=content, provider="p", model="m",
                         completion_status=CompletionStatus.COMPLETE)


def record(execution_id=EXEC_ID):
    return {"execution_id": execution_id, "outcome": "success"}


class ExecutionRequestTests(unittest.TestCase):
    def test_wraps_a_cns_request_unchanged(self):
        request = model_request(system_instruction="be brief", user_messages=("a", "b"),
                                max_output_tokens=64, generation_settings={"temperature": 0.2})
        wrapped = ExecutionRequest(request, "gemini", "caller-123")
        self.assertIs(wrapped.request, request)
        self.assertEqual(wrapped.request.user_messages, ("a", "b"))
        self.assertEqual(dict(wrapped.request.generation_settings), {"temperature": 0.2})

    def test_rejects_a_request_that_is_not_a_cns_model_request(self):
        with self.assertRaises(TypeError):
            ExecutionRequest({"model": "m"}, "gemini")

    def test_rejects_an_empty_or_padded_provider(self):
        for provider in ("", "   ", " gemini", None, 7):
            with self.subTest(provider=provider), self.assertRaises((TypeError, ValueError)):
                ExecutionRequest(model_request(), provider)

    def test_correlation_id_is_optional_and_bounded(self):
        self.assertIsNone(ExecutionRequest(model_request(), "groq").correlation_id)
        self.assertEqual(ExecutionRequest(model_request(), "groq", "x" * 128).correlation_id, "x" * 128)
        for bad in ("", "   ", "x" * 129, "line\nbreak"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ExecutionRequest(model_request(), "groq", bad)
        with self.assertRaises(TypeError):
            ExecutionRequest(model_request(), "groq", 123)

    def test_invalid_cns_request_is_rejected_by_cns_before_wrapping(self):
        with self.assertRaises(ValueError):
            model_request(user_messages=())


class FailureCategoryMappingTests(unittest.TestCase):
    def test_every_known_adapter_category_maps_to_exactly_one_category(self):
        expected = {
            # UAI-2 adapters and bridge
            "authentication": FailureCategory.AUTHENTICATION,
            "permission": FailureCategory.PERMISSION_DENIED,
            "rate_limit": FailureCategory.RATE_LIMIT,
            "timeout": FailureCategory.TIMEOUT,
            "connection_error": FailureCategory.CONNECTION,
            "http_error": FailureCategory.HTTP_ERROR,
            "invalid_request": FailureCategory.INVALID_REQUEST,
            "invalid_response": FailureCategory.INVALID_RESPONSE,
            "response_too_large": FailureCategory.RESPONSE_TOO_LARGE,
            "identity_mismatch": FailureCategory.MODEL_MISMATCH,
            "provider_error": FailureCategory.PROVIDER_ERROR,
            # CNS AnthropicProvider at 921fbf1
            "permission_denied": FailureCategory.PERMISSION_DENIED,
            "connection": FailureCategory.CONNECTION,
            "server": FailureCategory.SERVER,
            "unsupported_feature": FailureCategory.UNSUPPORTED_FEATURE,
        }
        for adapter_category, category in expected.items():
            with self.subTest(adapter_category=adapter_category):
                self.assertIs(failure_category(adapter_category), category)

    def test_unrecognized_or_non_string_categories_fall_back_to_provider_error(self):
        for value in ("brand_new_category", "", None, 401, b"timeout", "TIMEOUT"):
            with self.subTest(value=value):
                self.assertIs(failure_category(value), FailureCategory.PROVIDER_ERROR)

    def test_a_failure_category_passes_through(self):
        self.assertIs(failure_category(FailureCategory.TIMEOUT), FailureCategory.TIMEOUT)


class ExecutionResultTests(unittest.TestCase):
    def test_responded_result_keeps_the_cns_response_object(self):
        response = model_response()
        result = result_from_response(EXEC_ID, response, record())
        self.assertIs(result.status, ExecutionStatus.RESPONDED)
        self.assertIs(result.response, response)
        self.assertIsNone(result.failure)
        self.assertTrue(result.content_present)

    def test_failed_result_maps_the_adapter_category(self):
        result = result_from_failure(EXEC_ID, "connection_error", "connection failed", record())
        self.assertIs(result.status, ExecutionStatus.PROVIDER_FAILED)
        self.assertIsNone(result.response)
        self.assertEqual(result.failure, ExecutionFailure(FailureCategory.CONNECTION, "connection failed"))
        self.assertFalse(result.content_present)

    def test_empty_or_whitespace_content_is_responded_without_content(self):
        for content in ("", "   \n"):
            with self.subTest(content=content):
                result = result_from_response(EXEC_ID, model_response(content), record())
                self.assertIs(result.status, ExecutionStatus.RESPONDED)
                self.assertFalse(result.content_present)

    def test_status_must_match_exactly_one_of_response_or_failure(self):
        failure = ExecutionFailure(FailureCategory.TIMEOUT, "timed out")
        bad = [
            (ExecutionStatus.RESPONDED, None, None),
            (ExecutionStatus.RESPONDED, model_response(), failure),
            (ExecutionStatus.PROVIDER_FAILED, None, None),
            (ExecutionStatus.PROVIDER_FAILED, model_response(), failure),
        ]
        for status, response, fail in bad:
            with self.subTest(status=status, response=response, failure=fail), self.assertRaises(ValueError):
                ExecutionResult(EXEC_ID, status, response, fail, record())

    def test_execution_id_must_match_the_record(self):
        with self.assertRaises(ValueError):
            result_from_response(EXEC_ID, model_response(), record("stack-exec-" + "b" * 32))

    def test_record_is_read_only_at_the_top_level(self):
        result = result_from_response(EXEC_ID, model_response(), record())
        with self.assertRaises(TypeError):
            result.record["outcome"] = "failure"

    def test_correlation_id_is_echoed_and_validated_on_results(self):
        self.assertIsNone(result_from_response(EXEC_ID, model_response(), record()).correlation_id)
        responded = result_from_response(EXEC_ID, model_response(), record(), correlation_id="c-1")
        failed = result_from_failure(EXEC_ID, "timeout", "timed out", record(), correlation_id="c-2")
        self.assertEqual((responded.correlation_id, failed.correlation_id), ("c-1", "c-2"))
        for bad in ("", "x" * 129, "line\nbreak"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                result_from_response(EXEC_ID, model_response(), record(), correlation_id=bad)

    def test_failure_reason_is_bounded_and_non_empty(self):
        for reason in ("", "  ", "x" * 201):
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                ExecutionFailure(FailureCategory.TIMEOUT, reason)
        with self.assertRaises(TypeError):
            ExecutionFailure("timeout", "timed out")


if __name__ == "__main__":
    unittest.main()
