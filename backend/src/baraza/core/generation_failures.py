"""Why a draft could not be generated, in words that say what to fix.

Only the kind of failure and the provider's HTTP status are used: never the model's answer, the
prompt or the transcript.
"""

from baraza.llm.errors import (
    ContextTooLongError,
    InvalidModelOutputError,
    LLMAuthError,
    LLMServerError,
    LLMTimeoutError,
    ModelNotFoundError,
    ModelUnreachableError,
    OutputTruncatedError,
    QuotaExceededError,
    ResponseFormatUnsupportedError,
)

GENERIC = "Check the model service, then retry."

REASONS: tuple[tuple[type[Exception] | tuple[type[Exception], ...], str], ...] = (
    (
        ModelNotFoundError,
        "The model service does not know the model in BARAZA_LLM_MODEL (misspelled or retired). "
        "Check the name, then retry.",
    ),
    (LLMAuthError, "The model service refused the key in BARAZA_LLM_API_KEY."),
    (QuotaExceededError, "The model provider's quota or rate limit is reached. Retry later."),
    (
        (LLMTimeoutError, ModelUnreachableError, LLMServerError),
        "The model service did not answer. Check that it is running, then retry.",
    ),
    (
        OutputTruncatedError,
        "The model's answer was cut off. Raise BARAZA_LLM_MAX_OUTPUT_TOKENS, or choose a model "
        "that does not spend its output on long reasoning.",
    ),
    (ContextTooLongError, "The transcript is too long for this model."),
    (
        (InvalidModelOutputError, ResponseFormatUnsupportedError),
        "The model did not return valid minutes. Try BARAZA_LLM_STRUCTURED_OUTPUT=json_object "
        "or another model.",
    ),
)


def failure_reason(error: Exception) -> str:
    for kinds, reason in REASONS:
        if isinstance(error, kinds):
            return reason
    return GENERIC


def failure_message(error: Exception, *, kept_draft: bool) -> str:
    if kept_draft:
        return f"Regeneration failed; the previous draft is kept. {failure_reason(error)}"
    return f"Draft generation failed. {failure_reason(error)}"
