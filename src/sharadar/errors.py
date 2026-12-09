"""Exceptions raised by the Sharadar client."""

from __future__ import annotations

from typing import Optional

SUBSCRIBE_URL = "https://sharadar.com/subscribe?utm_source=python-client"


def subscribe_url(source: str = "python-client") -> str:
    return f"https://sharadar.com/subscribe?utm_source={source}"


ACCOUNT_URL = "https://sharadar.com/account"


class SharadarError(Exception):
    """Base class. `status` is the HTTP status, when there was a response."""

    def __init__(self, message: str, status: Optional[int] = None, description: Optional[str] = None):
        super().__init__(message)
        self.status = status
        self.description = description


class AuthenticationError(SharadarError):
    """The API key is missing or not valid for this request (HTTP 401)."""


class FreeTierError(SharadarError):
    """The request is outside the free sample (HTTP 403 "Exceeds free tier").

    The free sample covers roughly the Dow Jones 30 tickers. A paid key that is
    missing, mistyped or a placeholder is also treated as free tier.
    """


class NotAllowedError(SharadarError):
    """The request was refused (HTTP 403), for example an unknown table."""


class InvalidRequestError(SharadarError):
    """A parameter was rejected (HTTP 400). The message says which one."""


class NotFoundError(SharadarError):
    """The resource does not exist (HTTP 404)."""


class RateLimitError(SharadarError):
    """Too many requests (HTTP 429).

    `retry_after` is the number of seconds the API asked the caller to wait.
    `bulk_url` is set when the API suggests the bulk file for this table.
    """

    def __init__(
        self,
        message: str,
        status: Optional[int] = None,
        description: Optional[str] = None,
        retry_after: Optional[float] = None,
        bulk_url: Optional[str] = None,
    ):
        super().__init__(message, status, description)
        self.retry_after = retry_after
        self.bulk_url = bulk_url


class ServerError(SharadarError):
    """The API failed or timed out (HTTP 5xx). Narrow the query, or use bulk()."""
