import datetime as dt
import warnings

import pytest

import sharadar
from sharadar import Client, build_params


class FakeResponse:
    def __init__(self, status=200, json_body=None, text="", headers=None):
        self.status_code = status
        self._json = json_body
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json

    def iter_content(self, chunk_size):
        yield self.text.encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    """Returns queued responses in order and records each call."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, headers=None, **kwargs):
        self.calls.append({"url": url, "params": dict(params or {}), "headers": dict(headers or {}), **kwargs})
        return self.responses.pop(0)


def rows(n, start=0):
    return [{"ticker": "AAPL", "i": start + i} for i in range(n)]


def make(*responses, **kwargs):
    session = FakeSession(*responses)
    return Client(api_key=kwargs.pop("api_key", "k"), session=session, **kwargs), session


# ------------------------------------------------------------------ params


def test_build_params_maps_names_lists_and_dates():
    params = build_params(
        ticker=["AAPL", "MSFT"],
        start=dt.date(2024, 1, 2),
        end="2024-02-01",
        fields=("ticker", "date"),
        sort="date.asc",
        limit=5,
        calendardate__gte=dt.datetime(2020, 1, 1, 12),
        dimension="ARQ",
        skipped=None,
        filters={"table": "sp500"},
    )
    assert params == {
        "ticker": "AAPL,MSFT",
        "from": "2024-01-02",
        "to": "2024-02-01",
        "fields": "ticker,date",
        "sort": "date.asc",
        "limit": "5",
        "calendardate.gte": "2020-01-01",
        "dimension": "ARQ",
        "table": "sp500",
    }


def test_from_underscore_is_accepted():
    assert build_params(from_="2024-01-01") == {"from": "2024-01-01"}


# -------------------------------------------------------------------- keys


def test_key_precedence(monkeypatch):
    monkeypatch.delenv("SHARADAR_API_KEY", raising=False)
    assert Client().api_key == sharadar.SAMPLE_KEY
    assert Client().is_sample_key
    monkeypatch.setenv("SHARADAR_API_KEY", "from-env")
    assert Client().api_key == "from-env"
    assert Client(api_key="explicit").api_key == "explicit"


def test_key_goes_in_a_header_not_the_url():
    client, session = make(FakeResponse(json_body={"count": 0, "data": []}))
    client.get("stocks", ticker="AAPL")
    call = session.calls[0]
    assert call["url"] == "https://api.sharadar.com/v1.0/data/stocks"
    assert call["headers"]["x-api-key"] == "k"
    assert "api_key" not in call["params"]
    assert call["params"]["format"] == "json"
    assert "secret" not in repr(Client(api_key="secret"))


# -------------------------------------------------------------------- data


def test_get_returns_rows():
    client, _ = make(FakeResponse(json_body={"count": 2, "data": rows(2)}))
    assert client.get("stocks") == rows(2)


def test_get_all_follows_pages_until_a_short_page():
    client, session = make(
        FakeResponse(json_body={"data": rows(3)}),
        FakeResponse(json_body={"data": rows(3, 3)}),
        FakeResponse(json_body={"data": rows(1, 6)}),
    )
    pages = list(client.iter_pages("stocks", page_size=3, ticker="AAPL"))
    assert [len(p) for p in pages] == [3, 3, 1]
    assert [c["params"]["offset"] for c in session.calls] == ["0", "3", "6"]
    assert all(c["params"]["limit"] == "3" for c in session.calls)


def test_max_rows_stops_early_and_shrinks_the_last_page():
    client, session = make(
        FakeResponse(json_body={"data": rows(3)}),
        FakeResponse(json_body={"data": rows(2, 3)}),
    )
    out = [r for page in client.iter_pages("stocks", page_size=3, max_rows=5, ticker="AAPL") for r in page]
    assert len(out) == 5
    assert [c["params"]["limit"] for c in session.calls] == ["3", "2"]


def test_iter_pages_rejects_limit():
    client, _ = make()
    with pytest.raises(TypeError):
        list(client.iter_pages("stocks", limit=5))


def test_get_df_reads_csv_and_parses_dates():
    pd = pytest.importorskip("pandas")
    csv = "ticker,date,revenue\nAAPL,2024-01-02,114477000000\nAAPL,2024-01-03,5\n"
    client, session = make(FakeResponse(text=csv))
    df = client.get_df("stocks", ticker="AAPL", limit=10)
    assert session.calls[0]["params"]["format"] == "csv"
    assert list(df.columns) == ["ticker", "date", "revenue"]
    assert pd.api.types.is_datetime64_any_dtype(df["date"])
    assert df["revenue"].iloc[0] == 114477000000


def test_get_df_with_no_rows_keeps_the_columns():
    pytest.importorskip("pandas")
    client, _ = make(FakeResponse(text="ticker,date\n"))
    df = client.get_df("stocks", ticker="AAPL")
    assert list(df.columns) == ["ticker", "date"] and len(df) == 0


# ------------------------------------------------------------------ errors


def test_free_tier_error_points_at_subscribe():
    client, _ = make(
        FakeResponse(403, {"error": "Exceeds free tier", "description": "Please sign up at /subscribe."}),
        api_key=None,
    )
    client.api_key = sharadar.SAMPLE_KEY
    with pytest.raises(sharadar.FreeTierError) as info:
        client.get("stocks", ticker="MRNA")
    assert "sharadar.com/subscribe" in str(info.value)
    assert info.value.status == 403


def test_free_tier_error_with_a_real_key_says_check_the_key():
    client, _ = make(FakeResponse(403, {"error": "Exceeds free tier"}))
    with pytest.raises(sharadar.FreeTierError) as info:
        client.get("stocks", ticker="MRNA")
    assert "sharadar.com/account" in str(info.value)


@pytest.mark.parametrize(
    "status,body,exc",
    [
        (400, {"error": "Invalid fields", "description": "bad sort"}, sharadar.InvalidRequestError),
        (401, {"error": "Unauthorized"}, sharadar.AuthenticationError),
        (403, {"error": "Forbidden", "description": "Unknown table."}, sharadar.NotAllowedError),
        (404, {"error": "Not found"}, sharadar.NotFoundError),
        (503, {"error": "Query timed out"}, sharadar.ServerError),
    ],
)
def test_status_maps_to_exception(status, body, exc):
    client, _ = make(FakeResponse(status, body), max_retries=0)
    with pytest.raises(exc) as info:
        client.get("stocks")
    assert body["error"] in str(info.value)


def test_short_retry_after_is_waited_out(monkeypatch):
    slept = []
    monkeypatch.setattr("sharadar.client.time.sleep", slept.append)
    client, session = make(
        FakeResponse(429, {"error": "Too many"}, headers={"Retry-After": "1"}),
        FakeResponse(json_body={"data": rows(1)}),
    )
    assert client.get("stocks") == rows(1)
    assert slept == [1.0]
    assert len(session.calls) == 2


def test_long_retry_after_raises_with_the_bulk_hint(monkeypatch):
    monkeypatch.setattr("sharadar.client.time.sleep", lambda s: pytest.fail("should not sleep"))
    client, _ = make(
        FakeResponse(429, {"error": "Daily limit"}, headers={"Retry-After": "40000", "X-Sharadar-Bulk": "https://x/zip"})
    )
    with pytest.raises(sharadar.RateLimitError) as info:
        client.get("stocks")
    assert info.value.retry_after == 40000
    assert info.value.bulk_url == "https://x/zip"


def test_date_clamp_header_warns():
    client, _ = make(
        FakeResponse(json_body={"data": []}, headers={"X-Sharadar-Date-Clamped": "from=2025-12-09;to=2026-12-09;maxYears=1"})
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        client.get("stocks", start="1990-01-01")
    assert any(issubclass(w.category, sharadar.SharadarWarning) and "narrowed" in str(w.message) for w in caught)


# -------------------------------------------------------------------- bulk


def test_bulk_follows_the_link_without_sending_the_key(tmp_path):
    link = "https://bucket.example.com/bulk-sharadar/sp500.csv.zip?X-Amz-Signature=abc"
    client, session = make(
        FakeResponse(302, headers={"Location": link}),
        FakeResponse(200, text="zipbytes"),
    )
    target = client.bulk("sp500", years="full", path=tmp_path)
    assert target == str(tmp_path / "sp500.csv.zip")
    assert (tmp_path / "sp500.csv.zip").read_bytes() == b"zipbytes"
    first, second = session.calls
    assert first["params"] == {"years": "full"} and first["allow_redirects"] is False
    assert first["headers"]["x-api-key"] == "k"
    assert second["url"] == link
    assert "x-api-key" not in second["headers"]


# ------------------------------------------------------------------ schema


def test_schema_calls_send_no_key():
    client, session = make(
        FakeResponse(json_body={"tables": ["actions", "stocks"]}),
        FakeResponse(text="CREATE TABLE ..."),
    )
    assert client.tables() == ["actions", "stocks"]
    assert client.schema("stocks", format="sqlite").startswith("CREATE TABLE")
    assert all("x-api-key" not in c["headers"] for c in session.calls)
    assert session.calls[1]["params"] == {"format": "sqlite"}


def test_source_is_named_in_the_user_agent_and_the_subscribe_link():
    client, session = make(FakeResponse(403, {"error": "Exceeds free tier"}), source="mcp")
    client.api_key = sharadar.SAMPLE_KEY
    with pytest.raises(sharadar.FreeTierError) as info:
        client.get("stocks", ticker="MRNA")
    assert "utm_source=mcp" in str(info.value)
    assert session.calls[0]["headers"]["User-Agent"].endswith("(mcp)")


def test_get_csv_returns_text():
    client, session = make(FakeResponse(text="ticker,date\nAAPL,2024-01-02\n"))
    assert client.get_csv("stocks", ticker="AAPL", limit=1).splitlines()[0] == "ticker,date"
    assert session.calls[0]["params"] == {"ticker": "AAPL", "limit": "1", "format": "csv"}
