"""Official Python client for the Sharadar data API.

    import sharadar
    client = sharadar.Client()          # SHARADAR_API_KEY, or the free sample key
    client.get("stocks", ticker="AAPL", start="2024-01-01")

Docs: https://sharadar.com/docs/intro
"""

from ._version import __version__
from .client import BASE_URL, SAMPLE_KEY, TABLES, Client, SharadarWarning, build_params
from .errors import (
    AuthenticationError,
    FreeTierError,
    InvalidRequestError,
    NotAllowedError,
    NotFoundError,
    RateLimitError,
    ServerError,
    SharadarError,
)

__all__ = [
    "__version__",
    "BASE_URL",
    "SAMPLE_KEY",
    "TABLES",
    "Client",
    "SharadarWarning",
    "build_params",
    "SharadarError",
    "AuthenticationError",
    "FreeTierError",
    "InvalidRequestError",
    "NotAllowedError",
    "NotFoundError",
    "RateLimitError",
    "ServerError",
]
