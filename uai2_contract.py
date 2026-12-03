"""UAI-2 caller-facing execution contract over the CNS provider contract.

The caller builds a CNS ModelRequest and wraps it in an ExecutionRequest that
adds only what CNS deliberately leaves out: which provider to use and an
optional caller correlation id. The caller gets back an ExecutionResult that
holds either the CNS ModelResponse or a categorized failure, plus the
execution id and the UAI-2 provenance record for that execution.

This module defines types and pure functions only. It performs no I/O and
calls no provider. It does not redefine any CNS type.

Decisions applied:
- Provider failures are returned as PROVIDER_FAILED results, not raised.
  Invalid caller input still raises at construction.
- A response with empty content is RESPONDED with content_present False. It
  is not converted into a failure.
"""

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

from cns_composition.providers.protocol import ModelRequest, ModelResponse

__all__ = [
    "ExecutionStatus", "FailureCategory", "ExecutionRequest", "ExecutionFailure",
    "ExecutionResult", "failure_category", "result_from_response", "result_from_failure",
]

MAX_CORRELATION_ID_LENGTH = 128
MAX_REASON_LENGTH = 200


class ExecutionStatus(str, Enum):
    RESPONDED = "responded"              # a normalized ModelResponse came back, any CompletionStatus
    PROVIDER_FAILED = "provider_failed"  # no ModelResponse; see the failure


class FailureCategory(str, Enum):
    AUTHENTICATION = "authentication"
    PERMISSION_DENIED = "permission_denied"
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    SERVER = "server"
    HTTP_ERROR = "http_error"
    INVALID_REQUEST = "invalid_request"
    INVALID_RESPONSE = "invalid_response"
    RESPONSE_TOO_LARGE = "response_too_large"
    UNSUPPORTED_FEATURE = "unsupported_feature"
    MODEL_MISMATCH = "model_mismatch"
    PROVIDER_ERROR = "provider_error"    # fallback for anything unrecognized


# Adapter category strings in use today -> one FailureCategory each.
# Sources: the UAI-2 adapters and bridge, and the CNS AnthropicProvider
# exception classes at CNS 921fbf1.
_ADAPTER_CATEGORIES = {
    "authentication": FailureCategory.AUTHENTICATION,
    "permission": FailureCategory.PERMISSION_DENIED,          # UAI-2
    "permission_denied": FailureCategory.PERMISSION_DENIED,   # CNS Anthropic
    "rate_limit": FailureCategory.RATE_LIMIT,
    "timeout": FailureCategory.TIMEOUT,
    "connection_error": FailureCategory.CONNECTION,           # UAI-2
    "connection": FailureCategory.CONNECTION,                 # CNS Anthropic
    "server": FailureCategory.SERVER,                         # CNS Anthropic
    "http_error": FailureCategory.HTTP_ERROR,                 # UAI-2
    "invalid_request": FailureCategory.INVALID_REQUEST,
    "invalid_response": FailureCategory.INVALID_RESPONSE,
    "response_too_large": FailureCategory.RESPONSE_TOO_LARGE,
    "unsupported_feature": FailureCategory.UNSUPPORTED_FEATURE,
    "identity_mismatch": FailureCategory.MODEL_MISMATCH,      # UAI-2 bridge
    "provider_error": FailureCategory.PROVIDER_ERROR,
}


def _check_correlation_id(value: Any) -> None:
    """A correlation id is optional: None, or 1 to 128 printable characters."""
    if value is None:
        return
    if not isinstance(value, str):
        raise TypeError("correlation_id must be a string or None")
    if not value.strip() or len(value) > MAX_CORRELATION_ID_LENGTH or not value.isprintable():
        raise ValueError(
            f"correlation_id must be 1 to {MAX_CORRELATION_ID_LENGTH} printable characters")


def failure_category(adapter_category: Any) -> FailureCategory:
    """Map an adapter's category string to the shared vocabulary.

    Anything unrecognized, including a non-string, maps to PROVIDER_ERROR, so
    an unknown failure can never read as something more specific.
    """
    if isinstance(adapter_category, FailureCategory):
        return adapter_category
    if not isinstance(adapter_category, str):
        return FailureCategory.PROVIDER_ERROR
    return _ADAPTER_CATEGORIES.get(adapter_category, FailureCategory.PROVIDER_ERROR)


@dataclass(frozen=True)
class ExecutionRequest:
    """A CNS ModelRequest plus the provider to run it on."""

    request: ModelRequest
    provider: str
    correlation_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.request, ModelRequest):
            raise TypeError("request must be a CNS ModelRequest")
        if not isinstance(self.provider, str) or not self.provider.strip():
            raise ValueError("provider must be a non-empty string")
        if self.provider != self.provider.strip():
            raise ValueError("provider must not have surrounding whitespace")
        _check_correlation_id(self.correlation_id)


@dataclass(frozen=True)
class ExecutionFailure:
    """Why no ModelResponse came back. The reason is sanitized text."""

    category: FailureCategory
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.category, FailureCategory):
            raise TypeError("category must be a FailureCategory")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("reason must be a non-empty string")
        if len(self.reason) > MAX_REASON_LENGTH:
            raise ValueError(f"reason must be at most {MAX_REASON_LENGTH} characters")


@dataclass(frozen=True)
class ExecutionResult:
    """Exactly one of response or failure, matching status.

    correlation_id echoes the caller's id. It is not bound into v1
    provenance records.
    """

    execution_id: str
    status: ExecutionStatus
    response: ModelResponse | None
    failure: ExecutionFailure | None
    record: Mapping[str, Any]
    correlation_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.execution_id, str) or not self.execution_id.strip():
            raise ValueError("execution_id must be a non-empty string")
        _check_correlation_id(self.correlation_id)
        if not isinstance(self.status, ExecutionStatus):
            raise TypeError("status must be an ExecutionStatus")
        if not isinstance(self.record, Mapping):
            raise TypeError("record must be a mapping")
        if "execution_id" in self.record and self.record["execution_id"] != self.execution_id:
            raise ValueError("execution_id does not match the provenance record")
        if self.status is ExecutionStatus.RESPONDED:
            if not isinstance(self.response, ModelResponse) or self.failure is not None:
                raise ValueError("a RESPONDED result needs a ModelResponse and no failure")
        else:
            if not isinstance(self.failure, ExecutionFailure) or self.response is not None:
                raise ValueError("a PROVIDER_FAILED result needs a failure and no response")
        # Read-only view of the record's top level. Nested values are not copied.
        object.__setattr__(self, "record", MappingProxyType(dict(self.record)))

    @property
    def content_present(self) -> bool:
        """True when a response came back with non-whitespace content."""
        return self.response is not None and bool(self.response.content.strip())


def result_from_response(execution_id: str, response: ModelResponse,
                         record: Mapping[str, Any], *,
                         correlation_id: str | None = None) -> ExecutionResult:
    """A RESPONDED result. The CNS ModelResponse is kept as the same object."""
    return ExecutionResult(execution_id, ExecutionStatus.RESPONDED, response, None, record,
                           correlation_id)


def result_from_failure(execution_id: str, adapter_category: Any, reason: str,
                        record: Mapping[str, Any], *,
                        correlation_id: str | None = None) -> ExecutionResult:
    """A PROVIDER_FAILED result, with the adapter category mapped."""
    failure = ExecutionFailure(failure_category(adapter_category), reason)
    return ExecutionResult(execution_id, ExecutionStatus.PROVIDER_FAILED, None, failure, record,
                           correlation_id)
