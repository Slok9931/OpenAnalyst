from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.llm.errors import (
    LLMAuthenticationError,
    LLMConnectionError,
    LLMError,
    LLMInvalidRequestError,
    LLMModelNotFoundError,
    LLMQuotaExceededError,
    LLMRateLimitError,
    LLMServiceError,
    LLMTimeoutError,
)
from app.llm.providers import ProviderSpec

DiagnosisCode = Literal[
    "invalid_api_key",
    "quota_exceeded",
    "rate_limited",
    "model_not_found",
    "timeout",
    "network_error",
    "invalid_request",
    "provider_error",
    "unknown_error",
]


class Diagnosis(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: DiagnosisCode
    message: str


def _format_seconds(value: float) -> str:
    text = str(int(value)) if float(value).is_integer() else f"{value:.1f}"
    return f"{text} second" if text == "1" else f"{text} seconds"


def _model_not_found(spec: ProviderSpec, error: LLMError, model: str) -> Diagnosis:
    if spec.supports_api_base and "model" not in (error.detail or "").lower():
        url_hint = (
            "it usually ends with /v1"
            if spec.id == "openai_compatible"
            else "Ollama normally listens on http://localhost:11434"
        )
        return Diagnosis(
            code="model_not_found",
            message=(
                f"{spec.display_name} answered 'not found'. Check that the base URL is correct "
                f"({url_hint}) and that the model name is right."
            ),
        )
    if spec.id == "ollama":
        return Diagnosis(
            code="model_not_found",
            message=(
                f"Ollama does not have the model '{model}'. "
                f"Download it first with: ollama pull {model}"
            ),
        )
    return Diagnosis(
        code="model_not_found",
        message=(
            f"{spec.display_name} could not find the model '{model}'. "
            "Check the spelling and that your account has access to it."
        ),
    )


def diagnose(
    error: LLMError, spec: ProviderSpec, *, model: str, timeout_seconds: float
) -> Diagnosis:
    name = spec.display_name
    if isinstance(error, LLMAuthenticationError):
        if spec.requires_api_key:
            message = (
                f"{name} rejected the API key. Check that it is correct, still active, "
                "and allowed to use this model."
            )
        else:
            message = f"{name} rejected the request. The server may require an API key."
        return Diagnosis(code="invalid_api_key", message=message)
    if isinstance(error, LLMQuotaExceededError):
        return Diagnosis(
            code="quota_exceeded",
            message=(
                f"{name} reports that this account has no remaining quota or credits. "
                "Check your plan and billing, or use a different key or provider."
            ),
        )
    if isinstance(error, LLMRateLimitError):
        return Diagnosis(
            code="rate_limited",
            message=f"{name} is rate limiting requests. Wait a moment and try again.",
        )
    if isinstance(error, LLMModelNotFoundError):
        return _model_not_found(spec, error, model)
    if isinstance(error, LLMTimeoutError):
        return Diagnosis(
            code="timeout",
            message=(
                f"{name} did not respond within {_format_seconds(timeout_seconds)}. "
                "The service may be busy or the model may still be loading. Try again."
            ),
        )
    if isinstance(error, LLMConnectionError):
        if spec.supports_api_base:
            message = (
                f"Could not connect to {name}. Check that the server is running and that "
                "the base URL is correct."
            )
        else:
            message = f"Could not reach {name}. Check your internet connection and try again."
        return Diagnosis(code="network_error", message=message)
    if isinstance(error, LLMInvalidRequestError):
        return Diagnosis(
            code="invalid_request",
            message=f"{name} rejected the test request. This model may not be supported.",
        )
    if isinstance(error, LLMServiceError):
        return Diagnosis(
            code="provider_error",
            message=f"{name} had a problem on its side. Try again shortly.",
        )
    return Diagnosis(code="unknown_error", message=f"The test call to {name} failed unexpectedly.")
