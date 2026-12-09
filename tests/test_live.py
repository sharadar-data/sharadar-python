"""Calls the real API with the free sample key. Run with: pytest -m live"""

import warnings

import pytest

import sharadar

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def client():
    return sharadar.Client(api_key=sharadar.SAMPLE_KEY)


def test_single_ticker_prices(client):
    rows = client.get("stocks", ticker="AAPL", start="2024-01-02", end="2024-01-05", sort="date.asc")
    assert [r["date"] for r in rows] == ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    assert {"open", "high", "low", "close", "volume", "closeadj"} <= set(rows[0])


def test_column_filters_and_fields(client):
    rows = client.get(
        "fundamentals",
        ticker="AAPL",
        dimension="ARQ",
        calendardate__gte="2023-01-01",
        calendardate__lte="2023-12-31",
        fields=["ticker", "calendardate", "revenue"],
    )
    assert len(rows) == 4
    assert set(rows[0]) == {"ticker", "calendardate", "revenue"}


def test_paging_matches_one_request(client):
    query = dict(ticker="AAPL", start="2024-01-01", end="2024-03-31", sort="date.asc")
    whole = client.get("stocks", **query)
    paged = [r for page in client.iter_pages("stocks", page_size=25, **query) for r in page]
    assert paged == whole and len(whole) > 50


def test_dataframe(client):
    pd = pytest.importorskip("pandas")
    df = client.get_df("stocks", ticker=["AAPL", "MSFT"], start="2024-01-02", end="2024-01-31")
    assert set(df["ticker"]) == {"AAPL", "MSFT"}
    assert pd.api.types.is_datetime64_any_dtype(df["date"])
    assert len(df) == 42  # 21 trading days, two tickers


def test_out_of_sample_ticker_is_a_free_tier_error(client):
    with pytest.raises(sharadar.FreeTierError):
        client.get("stocks", ticker="MRNA", limit=1)


def test_bad_sort_is_an_invalid_request(client):
    with pytest.raises(sharadar.InvalidRequestError):
        client.get("stocks", ticker="AAPL", sort="bogus")


def test_wide_unfiltered_range_warns(client):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        client.get("stocks", start="1990-01-01", limit=1)
    assert any(issubclass(w.category, sharadar.SharadarWarning) for w in caught)


def test_schema_and_dictionary(client):
    assert "stocks" in client.tables()
    assert "CREATE TABLE" in client.schema("sp500", format="sqlite")
    columns = {row["indicator"] for row in client.describe("sp500")}
    assert {"date", "action", "ticker"} <= columns


def test_bulk_needs_a_paid_key(client):
    with pytest.raises(sharadar.SharadarError) as info:
        client.bulk_url("sp500")
    assert info.value.status in (401, 403)
