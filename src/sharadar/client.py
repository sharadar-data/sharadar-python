"""Client for the Sharadar data API (https://api.sharadar.com/v1.0)."""

from __future__ import annotations

import datetime as _dt
import io
import os
import time
import warnings
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Union

import requests

from ._version import __version__
from .errors import (
    ACCOUNT_URL,
    subscribe_url,
    AuthenticationError,
    FreeTierError,
    InvalidRequestError,
    NotAllowedError,
    NotFoundError,
    RateLimitError,
    ServerError,
    SharadarError,
)

BASE_URL = "https://api.sharadar.com/v1.0"
SAMPLE_KEY = "test-api-key"
ENV_KEY = "SHARADAR_API_KEY"

#: Tables served by the API. Legacy codes (SF1, SEP, SFP, SF2, SF3, ...) also work.
TABLES = (
    "fundamentals",
    "stocks",
    "funds",
    "daily",
    "metrics",
    "tickers",
    "actions",
    "events",
    "sp500",
    "insiders",
    "holdings",
    "holdings_ticker",
    "holdings_investor",
    "descriptions",
)

PAGE_SIZE = 10000
_MAX_AUTO_WAIT = 30.0

Row = Dict[str, Any]
Value = Union[str, int, float, _dt.date, Iterable[Union[str, int, float]]]


class SharadarWarning(UserWarning):
    """The API answered, but changed or flagged something about the request."""


def _format_value(value: Any) -> str:
    if isinstance(value, _dt.datetime):
        return value.date().isoformat()
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    if isinstance(value, Iterable):
        return ",".join(_format_value(v) for v in value)
    return str(value)


def build_params(
    start: Optional[Value] = None,
    end: Optional[Value] = None,
    fields: Optional[Value] = None,
    sort: Optional[str] = None,
    limit: Optional[int] = None,
    offset: Optional[int] = None,
    filters: Optional[Mapping[str, Any]] = None,
    **columns: Any,
) -> Dict[str, str]:
    """Turn keyword arguments into API query parameters.

    `start` and `end` become `from` and `to`. A list becomes a comma-separated
    value. A keyword such as `calendardate__gte` becomes `calendardate.gte`.
    `filters` passes parameter names through unchanged.
    """
    params: Dict[str, str] = {}
    named = {"from": start, "to": end, "fields": fields, "sort": sort, "limit": limit, "offset": offset}
    for key, value in named.items():
        if value is not None:
            params[key] = _format_value(value)
    for key, value in columns.items():
        if value is None:
            continue
        name = key[:-1] if key == "from_" else key
        params[name.replace("__", ".")] = _format_value(value)
    for key, value in (filters or {}).items():
        if value is not None:
            params[str(key)] = _format_value(value)
    return params


class Client:
    """Sharadar API client.

    The key is read from `api_key`, then the `SHARADAR_API_KEY` environment
    variable. With neither, the client uses the free sample key, which returns
    a limited set of tickers (roughly the Dow Jones 30).

        import sharadar
        client = sharadar.Client()
        rows = client.get("stocks", ticker="AAPL", start="2024-01-01")
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = BASE_URL,
        timeout: float = 60.0,
        max_retries: int = 2,
        session: Optional[requests.Session] = None,
        source: str = "python-client",
    ):
        self.api_key = api_key or os.environ.get(ENV_KEY) or SAMPLE_KEY
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = session or requests.Session()
        #: Names the calling tool in the User-Agent and in links back to sharadar.com.
        self.source = source
        #: Headers of the most recent response (rate-limit counters and notices).
        self.last_headers: Mapping[str, str] = {}

    @property
    def is_sample_key(self) -> bool:
        return self.api_key == SAMPLE_KEY

    def __repr__(self) -> str:
        key = "sample key" if self.is_sample_key else "key set"
        return f"<sharadar.Client {self.base_url} ({key})>"

    # ------------------------------------------------------------------ HTTP

    def _headers(self, authenticated: bool = True) -> Dict[str, str]:
        agent = f"sharadar-python/{__version__}"
        if self.source != "python-client":
            agent += f" ({self.source})"
        headers = {"User-Agent": agent}
        if authenticated:
            headers["x-api-key"] = self.api_key
        return headers

    def _request(
        self,
        path: str,
        params: Optional[Mapping[str, str]] = None,
        authenticated: bool = True,
        allow_redirects: bool = True,
        stream: bool = False,
    ) -> requests.Response:
        url = f"{self.base_url}/{path.lstrip('/')}"
        attempt = 0
        while True:
            try:
                response = self.session.get(
                    url,
                    params=params,
                    headers=self._headers(authenticated),
                    timeout=self.timeout,
                    allow_redirects=allow_redirects,
                    stream=stream,
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt < self.max_retries:
                    attempt += 1
                    time.sleep(min(2.0**attempt, _MAX_AUTO_WAIT))
                    continue
                raise SharadarError(f"Could not reach the Sharadar API: {exc}") from exc

            self.last_headers = response.headers
            if response.status_code < 400:
                self._warn_from_headers(response)
                return response

            error = self._error_from(response)
            # A short Retry-After means "one of your queries is still running".
            # A long one is a daily limit, which waiting here will not clear.
            if (
                isinstance(error, RateLimitError)
                and attempt < self.max_retries
                and error.retry_after is not None
                and error.retry_after <= _MAX_AUTO_WAIT
            ):
                attempt += 1
                time.sleep(error.retry_after)
                continue
            raise error

    def _warn_from_headers(self, response: requests.Response) -> None:
        clamped = response.headers.get("X-Sharadar-Date-Clamped")
        if clamped:
            warnings.warn(
                f"The API narrowed the date range of this request ({clamped}). "
                "Filter by ticker for deeper history, or use bulk() for a whole table.",
                SharadarWarning,
                stacklevel=4,
            )
        bulk = response.headers.get("X-Sharadar-Bulk")
        if bulk:
            warnings.warn(
                f"The API suggests the bulk file for this table: {bulk}",
                SharadarWarning,
                stacklevel=4,
            )

    def _error_from(self, response: requests.Response) -> SharadarError:
        status = response.status_code
        error, description = "", ""
        try:
            body = response.json()
            error = str(body.get("error") or "")
            description = str(body.get("description") or "")
        except ValueError:
            error = response.text[:200].strip()
        message = ": ".join(part for part in (error, description) if part) or f"HTTP {status}"

        if status == 401:
            return AuthenticationError(
                f"{message} Set {ENV_KEY} to the API key shown at {ACCOUNT_URL}.", status, description
            )
        if status == 403 and "free tier" in error.lower():
            hint = (
                "This request is outside the free sample. "
                if self.is_sample_key
                else "The key sent is being treated as free tier. Check that it is the key shown at "
                f"{ACCOUNT_URL} and that the plan covers this table. "
            )
            return FreeTierError(f"{error}. {hint}Plans: {subscribe_url(self.source)}", status, description)
        if status == 403:
            return NotAllowedError(message, status, description)
        if status == 400:
            return InvalidRequestError(message, status, description)
        if status == 404:
            return NotFoundError(message, status, description)
        if status == 429:
            retry_after: Optional[float] = None
            try:
                retry_after = float(response.headers.get("Retry-After", ""))
            except ValueError:
                pass
            return RateLimitError(
                message, status, description, retry_after, response.headers.get("X-Sharadar-Bulk")
            )
        if status >= 500:
            return ServerError(
                f"{message} Narrow the query (ticker, dates, fields), or use bulk() for a whole table.",
                status,
                description,
            )
        return SharadarError(message, status, description)

    # ------------------------------------------------------------------ data

    def get(self, table: str, **query: Any) -> List[Row]:
        """One request to a table. Returns a list of row dicts.

        Common arguments: `ticker` (one, or a list), `start` and `end`
        (YYYY-MM-DD or a date), `fields`, `sort` (for example "date.asc"),
        `limit`, `offset`. Any other keyword filters on that column, if it is
        one of the table's filter columns (see describe()), and
        `column__gte`, `__gt`, `__lte`, `__lt` compare:

            client.get("fundamentals", ticker="AAPL", dimension="ARQ",
                       calendardate__gte="2020-01-01")

        A single request returns at most 10,000 rows. Use get_all() or
        iter_pages() for more.
        """
        params = build_params(**query)
        params["format"] = "json"
        response = self._request(f"data/{table}", params)
        return response.json().get("data", [])

    def get_csv(self, table: str, **query: Any) -> str:
        """One request to a table, returned as CSV text with a header line.

        Takes the same arguments as get().
        """
        params = build_params(**query)
        params["format"] = "csv"
        return self._request(f"data/{table}", params).text

    def iter_pages(
        self, table: str, page_size: int = PAGE_SIZE, max_rows: Optional[int] = None, **query: Any
    ) -> Iterator[List[Row]]:
        """Yield pages of rows until the result is exhausted or `max_rows` is reached."""
        if "limit" in query:
            raise TypeError("iter_pages() takes page_size and max_rows, not limit")
        offset = int(query.pop("offset", 0) or 0)
        fetched = 0
        while True:
            size = page_size if max_rows is None else min(page_size, max_rows - fetched)
            if size <= 0:
                return
            page = self.get(table, limit=size, offset=offset, **query)
            if page:
                yield page
            fetched += len(page)
            offset += len(page)
            if len(page) < size:
                return

    def get_all(self, table: str, max_rows: Optional[int] = None, **query: Any) -> List[Row]:
        """Like get(), but follows pages. For a whole table use bulk() instead."""
        rows: List[Row] = []
        for page in self.iter_pages(table, max_rows=max_rows, **query):
            rows.extend(page)
        return rows

    def get_df(self, table: str, max_rows: Optional[int] = None, **query: Any):
        """Like get_all(), but returns a pandas DataFrame (needs `pip install sharadar[pandas]`).

        Date columns are parsed. Without `limit` or `max_rows` every page is fetched.
        """
        try:
            import pandas as pd
        except ImportError as exc:  # pragma: no cover
            raise ImportError("get_df() needs pandas: pip install 'sharadar[pandas]'") from exc

        if "limit" in query:
            if max_rows is not None:
                raise TypeError("Pass limit or max_rows, not both")
            max_rows = int(query.pop("limit"))
        offset = int(query.pop("offset", 0) or 0)
        frames = []
        fetched = 0
        text = ""
        while True:
            size = PAGE_SIZE if max_rows is None else min(PAGE_SIZE, max_rows - fetched)
            if size <= 0:
                break
            text = self.get_csv(table, limit=size, offset=offset, **query)
            frame = pd.read_csv(io.StringIO(text))
            if len(frame):
                frames.append(frame)
            fetched += len(frame)
            offset += len(frame)
            if len(frame) < size:
                break
        if not frames:
            # No rows: keep the column names from the header line.
            return pd.read_csv(io.StringIO(text), nrows=0) if text.strip() else pd.DataFrame()
        df = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
        for column in df.columns:
            if column in _DATE_COLUMNS:
                df[column] = pd.to_datetime(df[column], errors="coerce")
        return df

    # ------------------------------------------------------------------ bulk

    def bulk_url(self, table: str, years: Union[int, str] = "full") -> str:
        """A short-lived download link for a whole table as a zipped CSV.

        `years` is 5, 10 or "full", and must be within the history of the plan.
        Needs a paid key.
        """
        response = self._request(
            f"data/{table}", {"years": str(years)}, allow_redirects=False
        )
        location = response.headers.get("Location")
        if not location:
            raise SharadarError("The API did not return a download link.", response.status_code)
        return location

    def bulk(
        self,
        table: str,
        years: Union[int, str] = "full",
        path: Union[str, "os.PathLike[str]", None] = None,
        chunk_size: int = 1 << 20,
    ) -> str:
        """Download a whole table as a zipped CSV. Returns the path of the file.

        `path` may be a directory or a file name. The default is the current
        directory, with the file named like `stocks-5Y.csv.zip`.

            import pandas as pd
            df = pd.read_csv(client.bulk("sp500"))
        """
        url = self.bulk_url(table, years)
        name = url.split("?", 1)[0].rsplit("/", 1)[-1] or f"{table}.csv.zip"
        target = os.fspath(path) if path is not None else "."
        if os.path.isdir(target):
            target = os.path.join(target, name)
        partial = target + ".part"
        # The link is pre-signed: fetch it without the API key header.
        with self.session.get(
            url, headers=self._headers(authenticated=False), stream=True, timeout=self.timeout
        ) as download:
            if download.status_code >= 400:
                raise SharadarError(
                    f"Bulk download failed with HTTP {download.status_code}.", download.status_code
                )
            with open(partial, "wb") as handle:
                for chunk in download.iter_content(chunk_size):
                    handle.write(chunk)
        os.replace(partial, target)
        return target

    # ---------------------------------------------------------------- schema

    def tables(self) -> List[str]:
        """Names of the tables, from the public schema index (no key needed)."""
        return list(self._request("schema", authenticated=False).json().get("tables", []))

    def schema(self, table: str, format: str = "postgres") -> str:
        """`CREATE TABLE` statement for a table. `format`: postgres, sqlite or mysql."""
        return self._request(f"schema/{table}", {"format": format}, authenticated=False).text

    def describe(self, table: Optional[str] = None) -> List[Row]:
        """The data dictionary: one row per column, with title, description and unit.

        Without `table`, returns every column of every table.
        """
        query: Dict[str, Any] = {}
        if table:
            query["filters"] = {"table": table}
        return self.get("descriptions", **query)


_DATE_COLUMNS = frozenset(
    {
        "date",
        "calendardate",
        "datekey",
        "reportperiod",
        "lastupdated",
        "filingdate",
        "transactiondate",
        "dateexercisable",
        "expirationdate",
        "firstadded",
        "firstpricedate",
        "lastpricedate",
        "firstquarter",
        "lastquarter",
    }
)
