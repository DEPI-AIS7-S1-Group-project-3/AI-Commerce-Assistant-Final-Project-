"""Errors every adapter raises, whatever the platform behind it."""


class AdapterError(Exception):
    """Base class. `code` is stable and safe to show to the agent."""

    code = "adapter_error"

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message or self.code)
        self.message = message or self.code
        if code:
            self.code = code


class NotFound(AdapterError):
    code = "not_found"


class InvalidRequest(AdapterError):
    code = "invalid_request"


class AdapterUnavailable(AdapterError):
    """The platform could not be reached (timeout, 5xx, network). Safe to retry later."""

    code = "platform_unavailable"
