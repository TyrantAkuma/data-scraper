"""Typed domain exceptions and exit code mappings for datascrap."""

from typing import Optional


class DataScrapException(Exception):
    """Base exception for all datascrap errors."""
    exit_code: int = 1

    def __init__(self, message: str, hint: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.hint = hint

    def format_user_message(self) -> str:
        """Formats actionable diagnostic error output for stderr."""
        class_name = self.__class__.__name__
        msg = f"[datascrap] ERROR [{class_name}]: {self.message}"
        if self.hint:
            msg += f"\n[datascrap] HINT: {self.hint}"
        return msg


class ConfigError(DataScrapException):
    """Raised on invalid CLI arguments, malformed YAML/JSON, or invalid job schema."""
    exit_code: int = 2


class NetworkError(DataScrapException):
    """Raised on unrecoverable HTTP errors (4xx/5xx), connection timeouts, DNS, or SSL failures."""
    exit_code: int = 3

    def __init__(
        self,
        message: str,
        hint: Optional[str] = None,
        status_code: Optional[int] = None,
        url: Optional[str] = None,
    ):
        super().__init__(message, hint)
        self.status_code = status_code
        self.url = url


class ExtractionError(DataScrapException):
    """Raised on invalid CSS/XPath selectors, unparseable document structures, or missing required fields."""
    exit_code: int = 4


class ExportError(DataScrapException):
    """Raised on filesystem errors, permission denied, or unsupported serialization formats."""
    exit_code: int = 1
