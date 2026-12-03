# HTTP interfaces

The [OpenAPI specification](openapi.yaml) describes all stock calculations, liveness, metadata and discovery. Each stock service also serves its browser form at `/`.

## Stock calculations

Use one value per recognized field in the GET query. POST accepts a JSON object and no query inputs. Use inclusive `YYYY-MM-DD` dates. HEAD accepts GET inputs and omits the response body. See the OpenAPI server lists for ports and paths.

| Service | Input | Result |
|---|---|---|
| S1 Stock Price History | `symbol`, `start_date`, `end_date` | Requested and effective dates, unadjusted price basis, source currency and an ascending list of available `{date, close}` observations. |
| S2 Stock Returns | `symbol`, `start_date`, `end_date` | Requested and effective dates, price basis, count and dated percentage returns from adjacent completed sessions. Each return is dated on the later session. |
| S3 Stock Volatility | Same as S2. `ticker` aliases `symbol`. | Sample standard deviation of daily returns and annualized volatility using √252. Percent fields are rounded to four decimals. Legacy fields without `_percent` contain ratios. At least three completed sessions are required. |
| S4 Moving Averages | Single symbol and dates, plus optional `exchange` (default `NYSE`). | Dated `sma_20` and `sma_50` values in the source currency with per-window reasons for nulls. The service includes up to 49 preceding sessions, and errors if every requested window is incomplete. |
| S5 Stock Comparison | `symbols`, dates and optional `exchange` (default `NYSE`). GET uses a comma-separated value. POST uses an array and may include an `exchanges` map for per-symbol calendars. | Requested dates, common effective dates and a ranking by unrounded percentage change. Exact ties use alphabetical symbol order. A failed symbol lookup fails the comparison. |

Successful calculations use raw daily closes. S1, S4 and S5 round only their final outputs. S2 and S3 round the final percentage fields. Exchange identities for S4 and S5 are supplied explicitly. S2 and S3 use the configured exchange calendar and the configured lag after session close. Their date validation and completion use the exchange timezone. S1 uses UTC for future-date validation. S4 and S5 use the service host's date.

```sh
curl "http://localhost:5002/api/v1/stock-returns?symbol=IBM&start_date=2025-01-06&end_date=2025-01-08"
curl "http://localhost:5005/api/v1/comparison?symbols=IBM,MSFT&start_date=2025-01-06&end_date=2025-01-08"
```

Replace the example dates with a range supported by your provider access. Requests to a live deployment consume provider quota.

## Stock errors

The envelope is `{"error":{"code":"…","message":"…"}}`, with optional `field` or `symbol` details. HTTP status and code are both part of the contract.

| HTTP | Codes and meaning |
|---:|---|
| 400 | `INVALID_INPUT` or S2/S3's `MISSING_INPUT`, `INVALID_SYMBOL`, `INVALID_DATE`, `INVALID_DATE_RANGE`, `FUTURE_DATE`. |
| 404 | `UNKNOWN_SYMBOL`, `UNAVAILABLE_DATA`, or `NOT_FOUND` for an unknown route. |
| 405, 413, 415 | `METHOD_NOT_ALLOWED`, `PAYLOAD_TOO_LARGE`, `UNSUPPORTED_MEDIA_TYPE`. |
| 422 | `INSUFFICIENT_DATA`, `INCOMPLETE_DATA`, `INVALID_PRICE`, `CALENDAR_UNAVAILABLE`. |
| 429 | `UPSTREAM_RATE_LIMIT` for provider rate or quota limits. |
| 500 | `INTERNAL_ERROR` for an unexpected request failure. |
| 502 | `UPSTREAM_FAILURE` or `INVALID_DATA` for invalid data or upstream failure. |
| 503 | `CONFIGURATION_ERROR`, `DATA_UNAVAILABLE`, `HISTORY_UNAVAILABLE`, `SERVICE_BUSY`. |
| 504 | `UPSTREAM_TIMEOUT` for a provider timeout or exhausted lookup budget. |

## Consumer and registry

- Consumer `GET /` or `GET /consumer` renders discovery. `GET /api/services?q=...` returns the selected `registry` and name-sorted `services`, which include live metadata and the consumer's `title` and `page` fields. An empty query lists all live records, and an unmatched query returns an empty list. Both registries unavailable yields HTTP 503 `REGISTRY_UNAVAILABLE` on the API.
- Consumer `GET /services/<service_id>` returns a 302 to the live metadata URL, 404 for an unavailable service, 502 for an invalid address, or 503 during a two-registry outage. Browser routes return HTML on errors.
- Registry `POST /register` accepts `service_id`, `url`, and optional `name`, `description`, `api_url`. `POST /heartbeat` renews by `service_id` and returns 404 `NOT_REGISTERED` if the ID lacks a live lease. Invalid payloads return 400.
- Registry `GET /services?q=...` lists live records keyed by service ID, with `last_seen` in Unix seconds. The case-insensitive substring search matches ID, name or description. A starting registry returns 503 `REGISTRY_RECOVERING` while leases repopulate.
- All components provide `GET /health`. Registries also expose liveness at `/`. Stock `GET /service-info` exposes the metadata submitted to both registries.
