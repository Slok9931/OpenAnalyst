class LLMError(Exception):
    default_message = "The LLM request failed"

    def __init__(
        self,
        message: str | None = None,
        *,
        detail: str | None = None,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        resolved = message or self.default_message
        super().__init__(resolved)
        self.message = resolved
        self.detail = detail
        self.status_code = status_code
        self.retry_after = retry_after


class LLMAuthenticationError(LLMError):
    default_message = "The provider rejected the API key"


class LLMRateLimitError(LLMError):
    default_message = "The provider rate limit or quota was reached"


class LLMQuotaExceededError(LLMError):
    default_message = "The provider account has no remaining quota or credits"


class LLMModelNotFoundError(LLMError):
    default_message = "The model was not found for this provider"


class LLMTimeoutError(LLMError):
    default_message = "The provider did not respond in time"


class LLMConnectionError(LLMError):
    default_message = "Could not connect to the provider"


class LLMInvalidRequestError(LLMError):
    default_message = "The provider rejected the request"


class LLMServiceError(LLMError):
    default_message = "The provider returned an error"


class LLMCancelledError(LLMError):
    default_message = "The request was cancelled"


class LLMConfigurationError(LLMError):
    default_message = "The provider configuration is invalid"


class LLMConfigurationNotFoundError(LLMConfigurationError):
    default_message = "The saved provider configuration was not found"


class LLMStructuredOutputError(LLMError):
    default_message = "The model did not return valid structured output"

    def __init__(
        self,
        message: str | None = None,
        *,
        raw_output: str,
        detail: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message, detail=detail, status_code=status_code)
        self.raw_output = raw_output
