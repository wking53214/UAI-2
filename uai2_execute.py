"""The one UAI-2 execution entrypoint.

A caller builds an ExecutionRequest (a CNS ModelRequest plus a provider name)
and calls execute(). It never imports or builds a provider adapter itself.

execute() looks the provider up in a registry, builds the adapter for the
requested model from the environment, runs it through the bridge, validates
the provenance record the run produced, and returns an ExecutionResult.

- An unknown provider, missing configuration, or a request outside the active
  profile raises before any provider is called.
- A provider failure is returned as a PROVIDER_FAILED result with its record.
- A record that fails validation raises ProvenanceIntegrityError, so an
  unverifiable record is never returned as a result.

This module names no provider. The provider-specific construction still
lives in uai2_factory until adapters declare it themselves.
"""

import copy
import importlib.metadata
import json
import os
import traceback
from pathlib import Path
from typing import Any, Callable, Mapping

import cns_composition

from uai2_bridge import ProviderExecutionError
from uai2_contract import ExecutionRequest, ExecutionResult, result_from_failure, result_from_response
from uai2_factory import create_provider
from uai2_provenance_validate import validate_record

__all__ = [
    "UnknownProviderError", "ProviderConfigurationError", "UnsupportedRequestError",
    "ProvenanceIntegrityError", "ProviderRegistry", "default_registry", "cns_revision", "execute",
    "RECORD_REJECTED", "VALIDATOR_ERROR", "NO_RECORD",
]

# Why a record was not accepted. These are different facts and must not be conflated.
RECORD_REJECTED = "RECORD_REJECTED"  # validation completed and returned errors
VALIDATOR_ERROR = "VALIDATOR_ERROR"  # the validator raised; validation did not complete
NO_RECORD = "NO_RECORD"              # the execution produced no record, so nothing was validated

# build(model, environ, cns_package, cns_git_head) -> an object with generate_traced(ModelRequest)
Builder = Callable[[str, Mapping[str, str], str, "str | None"], Any]

DEFAULT_PROVIDERS = ("gemini", "groq", "cloudflare")


class UnknownProviderError(ValueError):
    """No provider is registered under the requested name."""


class ProviderConfigurationError(ValueError):
    """The provider could not be built: a model or credential setting is missing."""


class UnsupportedRequestError(ValueError):
    """The request uses something the active profile does not support."""


class ProvenanceIntegrityError(RuntimeError):
    """The provenance record produced for this execution was not accepted.

    classification says why:
    - RECORD_REJECTED: validation completed and returned errors (errors lists them).
    - VALIDATOR_ERROR: the validator raised, so validation did not complete.
      errors is empty and validator_exception holds the exception type,
      message, and formatted traceback. This does NOT establish that the
      record is malformed: the record may be fine and the validator broken.
    - NO_RECORD: the execution produced no record; record is None.

    record is a deep copy of the candidate (None for NO_RECORD). The candidate
    is UNTRUSTED and must never be stored as valid execution evidence.
    """

    def __init__(self, message: str, *, classification: str,
                 record: "Mapping[str, Any] | None" = None,
                 errors: "tuple[str, ...] | list[str]" = (),
                 validator_exception: "Mapping[str, str] | None" = None) -> None:
        if classification not in (RECORD_REJECTED, VALIDATOR_ERROR, NO_RECORD):
            raise ValueError(f"unknown classification {classification!r}")
        super().__init__(message)
        self.classification = classification
        self.record = record
        self.errors = tuple(errors)
        self.validator_exception = dict(validator_exception) if validator_exception else None


class ProviderRegistry:
    """Provider name -> builder. Registration is explicit; nothing is discovered."""

    def __init__(self) -> None:
        self._builders: dict[str, Builder] = {}

    def register(self, name: str, build: Builder) -> None:
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise ValueError("provider name must be a non-empty string without surrounding whitespace")
        if not callable(build):
            raise TypeError("build must be callable")
        if name in self._builders:
            raise ValueError(f"provider {name!r} is already registered")
        self._builders[name] = build

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._builders))

    def build(self, name: str, model: str, environ: Mapping[str, str],
              cns_package: str, cns_git_head: "str | None") -> Any:
        build = self._builders.get(name)
        if build is None:
            raise UnknownProviderError(f"no provider registered as {name!r}")
        return build(model, environ, cns_package, cns_git_head)


def _factory_builder(name: str) -> Builder:
    def build(model, environ, cns_package, cns_git_head):
        config = dict(environ)
        config["UAI2_PROVIDER"] = name
        config["UAI2_MODEL"] = model
        try:
            return create_provider(config, cns_package=cns_package, cns_git_head=cns_git_head)
        except ValueError as exc:
            # The factory's messages name the missing setting, never its value.
            raise ProviderConfigurationError(str(exc)) from None
    return build


def default_registry() -> ProviderRegistry:
    """The providers available today, built by uai2_factory."""
    registry = ProviderRegistry()
    for name in DEFAULT_PROVIDERS:
        registry.register(name, _factory_builder(name))
    return registry


def cns_revision() -> "str | None":
    """The CNS commit the imported provider contract came from, or None.

    Read from the installed cns package's install metadata. Returns None when
    cns was not installed from a git commit, or when the imported
    cns_composition is not that installed package's own file (for example a
    copy shadowing it on PYTHONPATH), so the revision is never misattributed.
    """
    try:
        dist = importlib.metadata.distribution("cns")
    except importlib.metadata.PackageNotFoundError:
        return None
    installed = Path(dist.locate_file("cns_composition/__init__.py")).resolve()
    if Path(cns_composition.__file__).resolve() != installed:
        return None
    text = dist.read_text("direct_url.json")
    if not text:
        return None
    try:
        commit = (json.loads(text).get("vcs_info") or {}).get("commit_id")
    except (ValueError, AttributeError):
        return None
    return commit if isinstance(commit, str) and commit else None


def _verify(record: Any, request: ExecutionRequest) -> None:
    if not isinstance(record, Mapping):
        raise ProvenanceIntegrityError(
            "the execution produced no provenance record, so nothing was validated",
            classification=NO_RECORD, record=None, errors=["no provenance record was produced"])
    candidate = copy.deepcopy(dict(record))
    try:
        # The active profile allows exactly one user message, so it is the prompt.
        errors = validate_record(candidate, prompt=request.request.user_messages[0])
    except Exception as exc:
        # Fail closed, and keep everything needed to diagnose it. The traceback is
        # preserved here and the original exception is chained as __cause__.
        raise ProvenanceIntegrityError(
            f"the validator raised {type(exc).__name__}; validation did not complete, so this "
            f"does not establish that the record is malformed or valid",
            classification=VALIDATOR_ERROR, record=candidate, errors=(),
            validator_exception={
                "type": type(exc).__name__,
                "message": str(exc),
                "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
            }) from exc
    if errors:
        raise ProvenanceIntegrityError(
            "provenance record failed validation: " + "; ".join(errors),
            classification=RECORD_REJECTED, record=candidate, errors=errors)


def execute(request: ExecutionRequest, *, registry: "ProviderRegistry | None" = None,
            environ: "Mapping[str, str] | None" = None) -> ExecutionResult:
    """Run one request through its provider and return a validated result."""
    if not isinstance(request, ExecutionRequest):
        raise TypeError("request must be an ExecutionRequest")
    registry = default_registry() if registry is None else registry
    env = dict(os.environ if environ is None else environ)
    provider = registry.build(
        request.provider, request.request.model, env,
        os.path.dirname(cns_composition.__file__), cns_revision())
    try:
        response, record = provider.generate_traced(request.request)
    except ProviderExecutionError as exc:
        record = exc.provenance
        _verify(record, request)
        return result_from_failure(record["execution_id"], exc.category, exc.reason, record,
                                   correlation_id=request.correlation_id)
    except ValueError as exc:
        # The bridge checks the profile before calling any provider.
        raise UnsupportedRequestError(str(exc)) from None
    _verify(record, request)
    return result_from_response(record["execution_id"], response, record,
                                correlation_id=request.correlation_id)
