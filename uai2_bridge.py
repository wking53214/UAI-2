"""Provider-neutral bridge into the CNS typed model contract."""

from dataclasses import dataclass

from cns_composition.providers.protocol import (
    CompletionStatus,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    TokenUsage,
)

from uai2_provenance import (
    build_record,
    logical_request_digest,
    new_execution_id,
    new_invocation_id,
    normalized_fields,
)

PORTABLE_MAX_OUTPUT_TOKENS = 512


class ProviderExecutionError(RuntimeError):
    """Sanitized, provider-neutral execution failure.

    adapter_evidence and provenance are per-call values attached to this
    exception. They are never stored on a shared adapter or bridge object.
    """

    def __init__(self, category: str, reason: str, *, adapter_evidence=None):
        super().__init__(reason)
        self.category = category
        self.reason = reason
        self.adapter_evidence = adapter_evidence
        self.provenance = None


@dataclass(frozen=True)
class ProviderResult:
    """Normalized result produced by a provider-specific adapter."""

    content: str
    provider: str
    model: str
    completion_status: CompletionStatus
    usage: TokenUsage | None = None
    request_id: str | None = None
    native_response: object | None = None
    adapter_evidence: object | None = None


class PortableTextProvider:
    """Bridge a bounded provider callable into the CNS typed contract."""

    def __init__(self, complete, provider: str, model: str, *, cns_package="", cns_git_head=None):
        if not callable(complete):
            raise TypeError("complete must be callable")
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("provider must be a non-empty string")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("model must be a non-empty string")

        self._complete = complete
        self._provider = provider
        self._model = model
        self._cns_package = cns_package
        self._cns_git_head = cns_git_head

    def generate(self, request: ModelRequest) -> ModelResponse:
        response, _record = self.generate_traced(request)
        return response

    def generate_traced(self, request: ModelRequest):
        """Return (ModelResponse, provenance record) for exactly one call.

        On failure, raises ProviderExecutionError whose .provenance holds the
        failure record for that same call.
        """
        if not isinstance(request, ModelRequest):
            raise TypeError("request must be a ModelRequest")
        if request.model != self._model:
            raise ValueError("request model does not match configured provider model")
        if request.system_instruction:
            raise ValueError("portable profile does not support system instructions")
        if len(request.user_messages) != 1:
            raise ValueError("portable profile requires exactly one user message")
        if request.max_output_tokens != PORTABLE_MAX_OUTPUT_TOKENS:
            raise ValueError("portable profile requires exactly 512 output tokens")
        if request.generation_settings:
            raise ValueError("portable profile does not support generation settings")

        execution_id = new_execution_id()
        invocation_id = new_invocation_id()
        request_digest = logical_request_digest(request)

        def finish(adapter_evidence, error_category, response_fields):
            return build_record(
                execution_id=execution_id,
                invocation_id=invocation_id,
                request_digest=request_digest,
                adapter_evidence=adapter_evidence,
                provider=self._provider,
                model=self._model,
                error_category=error_category,
                response_fields=response_fields,
                cns_package=self._cns_package,
                cns_git_head=self._cns_git_head,
            )

        try:
            result = self._complete(
                request.user_messages[0],
                request.max_output_tokens,
            )
        except Exception as exc:
            category = getattr(exc, "category", getattr(exc, "code", "provider_error"))
            reason = getattr(exc, "reason", "provider completion failed")
            if not isinstance(category, str) or not category:
                category = "provider_error"
            if not isinstance(reason, str) or not reason:
                reason = "provider completion failed"
            category = category[:80]
            failure = ProviderExecutionError(
                category, reason[:200],
                adapter_evidence=getattr(exc, "adapter_evidence", None),
            )
            failure.provenance = finish(failure.adapter_evidence, category, None)
            raise failure from None

        # Temporary compatibility path for existing text-only callables.
        # New provider adapters must return ProviderResult.
        if isinstance(result, str):
            result = ProviderResult(
                content=result,
                provider=self._provider,
                model=self._model,
                completion_status=CompletionStatus.COMPLETE,
            )

        adapter_evidence = getattr(result, "adapter_evidence", None)

        def fail(category, reason):
            failure = ProviderExecutionError(category, reason, adapter_evidence=adapter_evidence)
            failure.provenance = finish(adapter_evidence, category, None)
            return failure

        if not isinstance(result, ProviderResult):
            raise fail("invalid_response", "provider returned neither text nor ProviderResult") from None

        if result.provider != self._provider or result.model != self._model:
            raise fail("identity_mismatch", "provider response identity did not match configuration") from None

        try:
            response = ModelResponse(
                content=result.content,
                provider=result.provider,
                model=result.model,
                completion_status=result.completion_status,
                usage=result.usage,
                request_id=result.request_id,
                native_response=result.native_response,
            )
        except (TypeError, ValueError):
            raise fail("invalid_response", "provider returned invalid normalized response fields") from None

        record = finish(adapter_evidence, None, normalized_fields(response))
        return response, record
