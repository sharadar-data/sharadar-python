# sharadar

Official Python client for the [Sharadar](https://sharadar.com) data API: nearly 30 years of US public company data, point-in-time and survivorship-bias-free.

- Fundamentals (`fundamentals`, also known as SF1)
- Stock and fund prices (`stocks` / SEP, `funds` / SFP), daily metrics
- Tickers and metadata, corporate actions, material events, S&P 500 constituents
- Insider transactions (`insiders` / SF2) and institutional holdings (`holdings` / SF3)

This client talks to `https://api.sharadar.com/v1.0`, the direct Sharadar service. It is not for Nasdaq Data Link keys.

## Install

```bash
pip install sharadar            # rows as dicts
pip install "sharadar[pandas]"  # adds DataFrames
```

## Quick start

No key is needed to try it. Without one, the client uses the free sample, which covers roughly the Dow Jones 30 tickers:

```python
import sharadar

client = sharadar.Client()

rows = client.get("stocks", ticker="AAPL", start="2024-01-01", end="2024-01-31")
rows[0]
# {'ticker': 'AAPL', 'date': '2024-01-31', 'open': ..., 'close': ..., 'closeadj': ..., ...}
```

With a subscription, your key is shown on your [account page](https://sharadar.com/account). Set it once in your terminal (not in Python) before starting Python or Jupyter:

```bash
export SHARADAR_API_KEY=your-key          # Mac or Linux
$env:SHARADAR_API_KEY = "your-key"        # Windows PowerShell
```

`sharadar.Client()` picks it up. To set it from inside Python instead, pass `sharadar.Client(api_key="your-key")`. The key is sent as a request header, so it does not appear in URLs or logs. [Plans and prices](https://sharadar.com/subscribe?utm_source=python-client).

## Querying

```python
# Several tickers, chosen columns, oldest first
client.get(
    "stocks",
    ticker=["AAPL", "MSFT"],
    start="2024-01-01",
    fields=["ticker", "date", "closeadj"],
    sort="date.asc",
)

# Filter on a table's filter columns. __gte, __gt, __lte and __lt compare.
client.get(
    "fundamentals",
    ticker="AAPL",
    dimension="ARQ",
    calendardate__gte="2020-01-01",
)

# Delisted companies are in the same tables
client.get("tickers", ticker="LEHMQ")
```

| Argument | Meaning |
|---|---|
| `ticker` | One ticker or a list |
| `start`, `end` | Date range, `YYYY-MM-DD` or a `date` |
| `fields` | Columns to return |
| `sort` | One column, for example `date.asc` or `date.desc` |
| `limit`, `offset` | Page size and position |
| a filter column | Exact match, or a comparison with `__gte`, `__gt`, `__lte`, `__lt` |

Only some columns of each table are filters: `client.describe(table)` marks them with `isfilter` = `Y`, and the docs page for each table lists them. The API ignores a filter on any other column.

Legacy table codes (`SF1`, `SEP`, `SFP`, `SF2`, `SF3`, ...) work wherever a table name does.

`client.get_csv(...)` takes the same arguments and returns CSV text.

### More than one page

`get()` is one request. `get_all()` follows pages, and `iter_pages()` yields them one at a time:

```python
rows = client.get_all("stocks", ticker="AAPL", start="2000-01-01")

for page in client.iter_pages("insiders", ticker="AAPL"):
    ...
```

### DataFrames

```python
df = client.get_df("stocks", ticker=["AAPL", "MSFT"], start="2020-01-01")
prices = df.pivot(index="date", columns="ticker", values="closeadj")
```

Date columns are parsed, and every page is fetched unless you pass `limit` or `max_rows`.

## Whole tables: bulk downloads

For a whole table, download the zipped CSV instead of paging. This needs a paid key, and `years` (5, 10 or `"full"`) must be within the history of your plan:

```python
import pandas as pd

path = client.bulk("stocks", years=5)       # ./stocks-5Y.csv.zip
df = pd.read_csv(path, parse_dates=["date"])
```

`client.bulk_url(table, years)` returns the short-lived download link without fetching it.

## Tables and columns

```python
client.tables()                          # table names
client.describe("fundamentals")          # data dictionary: one row per column
client.schema("stocks", format="sqlite") # CREATE TABLE statement (postgres, sqlite, mysql)
```

Full documentation for each table is at [sharadar.com/docs](https://sharadar.com/docs/intro).

## Errors

Every error is a `sharadar.SharadarError` with a `status` attribute.

| Exception | When |
|---|---|
| `FreeTierError` | The request is outside the free sample. With a paid key, this means the key sent was not recognised: check `SHARADAR_API_KEY` |
| `AuthenticationError` | A key is required and was missing or invalid |
| `InvalidRequestError` | A parameter was rejected. The message names it |
| `NotAllowedError` | The request was refused, for example an unknown table |
| `RateLimitError` | Too many requests. `retry_after` is in seconds. Short waits are retried for you |
| `ServerError` | The query failed or timed out. Narrow it, or use `bulk()` |

A request for a long date range with no ticker returns a recent window and raises a `SharadarWarning` that says what was returned. Add a ticker for deep history, or use `bulk()` for the whole table.

## Notes

- Very large integers (for example `revenue`) arrive as strings in `get()` rows, so nothing is lost to floating point. `get_df()` returns them as numbers.
- `fundamentals` has several date columns. `datekey` is the filing date for as-reported dimensions, and `calendardate` is the normalised period. See the [fundamentals docs](https://sharadar.com/docs/fundamentals).

## License

The client code is MIT licensed. Data from the API is licensed under the [Sharadar terms](https://sharadar.com/terms).

Data provided by [Sharadar](https://sharadar.com).
