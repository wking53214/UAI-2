"""Strict bridge from CNS text-completion callables to ModelProvider."""

from cns_composition.providers.protocol import (
    CompletionStatus,
    ModelProvider,
    ModelRequest,
    ModelResponse,
)

PORTABLE_MAX_OUTPUT_TOKENS = 512


class ProviderExecutionError(RuntimeError):
    """Sanitized, provider-neutral execution failure."""

    def __init__(self, category: str, reason: str):
        super().__init__(reason)
        self.category = category
        self.reason = reason


class PortableTextProvider:
    """Bridge a bounded text-completion callable into the CNS typed contract.

    The supplied callable must already be configured to enforce the declared
    output-token limit. This class cannot verify a callable's internal config.
    """

    def __init__(
        self,
        complete,
        provider: str,
        model: str,
    ):
        if not callable(complete):
            raise TypeError("complete must be callable")
        if not provider or not isinstance(provider, str):
            raise ValueError("provider must be a non-empty string")
        if not model or not isinstance(model, str):
            raise ValueError("model must be a non-empty string")
        self._complete = complete
        self._provider = provider
        self._model = model

    def generate(self, request: ModelRequest) -> ModelResponse:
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

        try:
            content = self._complete(request.user_messages[0], request.max_output_tokens)
        except Exception as exc:
            category = getattr(exc, "code", "provider_error")
            reason = getattr(exc, "reason", "provider completion failed")
            if not isinstance(category, str) or not category:
                category = "provider_error"
            if not isinstance(reason, str) or not reason:
                reason = "provider completion failed"
            raise ProviderExecutionError(category[:80], reason[:200]) from None

        if not isinstance(content, str):
            raise ProviderExecutionError(
                "invalid_response", "provider did not return text"
            )

        # The underlying interop readers return only after a normal finish.
        # They do not expose usage, request IDs, or native response objects.
        return ModelResponse(
            content=content,
            provider=self._provider,
            model=self._model,
            completion_status=CompletionStatus.COMPLETE,
            usage=None,
            request_id=None,
            native_response=None,
        )
