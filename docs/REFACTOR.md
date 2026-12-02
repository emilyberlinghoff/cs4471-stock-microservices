# Refactoring and verification

## Original issues and changes

| Area | Original issue | Change |
|---|---|---|
| Repository | S1 and the backup registry used conflicting port conventions. S2 had its own Compose stack and environment example. Component layout and Python versions varied. | Moved the consumer and registry into packages and gave each stock service an `app.py` entry point and service module. Consolidated Compose, environment defaults, dependencies and the Python 3.12 Docker build. |
| Registration | Three implementations used different renewal paths. Some republished metadata on every tick, and S1 tried an unsupported deregistration endpoint. | All services publish at startup, use the same heartbeat protocol and re-register on a 404. Each registry has its own renewal thread and connection. Stopping a stock service lets its leases expire. |
| Failover | Discovery could return an empty or partial primary inventory immediately after restart. Registry heartbeat assumed a valid object and did not reject expired leases consistently. | Registry validates input, prunes using a monotonic clock, and pauses discovery for five seconds after startup. Consumer keeps using the backup during that pause and goes back to the primary once it answers successfully. |
| Independence | S3 loaded the S2 service and its lifecycle code using a modified import path. | Moved completed-session price loading to `common/`. Each stock image contains the shared modules and only its own service. |
| Provider | Services differed in retries, errors, client lifecycle and HTTP request bounds. | Unified Alpha Vantage calls and error classification. Added an 11-second lookup deadline, bounded parallel lookups and response size, and one retry for transient transport errors or HTTP 5xx. Provider credentials and messages are excluded from responses. |
| Calculations | Shared calendar needs previously coupled S2/S3. S4/S5 had duplicate exchange validation. | Kept the per-service calendar policies. Extracted shared parsing and calendar adapters. Preserved raw-close outputs, precision and ranking rules. S5 returns a structured error for prices outside the usable numeric range. |
| Presentation | S1 referenced an absent stylesheet and S2–S5 submitted straight to JSON. Consumer forms were tied to fixed IDs. | Each stock service now renders the same form layout, loading state, error display and results table with a raw JSON link. The directory redirects using registry metadata and accepts other registered service IDs. |
| Deployment and tests | Different Dockerfiles and no stack-wide liveness checks. Process test used old paths and ports. | One multi-stage Dockerfile, unprivileged runtime users, liveness checks and private registry ports. Retained the 39 S2 tests and system test. Added registry, configuration and Docker smoke checks. |

## Stock calculation policies

- **S1** reports provider observations in the date interval, rounded to four decimal places in the source currency.
- **S2 and S3** use completed sessions from the configured exchange calendar, after the close plus the publication lag. S2 calculates adjacent-session percentage returns. S3 requires at least three sessions, uses sample standard deviation, and annualizes by multiplying by the square root of 252.
- **S4** keeps the 20- and 50-session trailing windows and includes up to 49 sessions of history before the requested start. A gap leaves the affected SMA unavailable with a reason.
- **S5** checks expected prices on each symbol's exchange, compares common first and last sessions, and ranks on exact percentage change before rounding. Its symbol lookups run concurrently within the request deadline.

## API contract changes

| Interface | Current contract |
|---|---|
| Calculation | S1 and S2 paths still work. S3–S5 support the versioned routes in the README and retain their original unversioned GET/POST routes. Successful calculation fields retain their meanings. S3's legacy volatility fields are ratios, and its `_percent` fields are percentages. |
| Inputs | GET and HEAD use one query value per recognized field. POST requires a JSON object, with no query inputs. Additional and duplicate query fields are rejected consistently. S5's POST JSON array and exchange override map remain available. |
| Health and metadata | Stock `/health` returns `status: "ok"` and `service_id`. S3's root now serves its form. Stock `/service-info` returns `service_id`, `name`, `description`, `url` and `api_url`. The metadata `url` points to the service page and `api_url` points to the calculation route. These fields replace S2's old `id` and `title` convention and unify the registration payload. |
| Consumer | `GET /api/services` retains `registry`, `services`, and result `page` and `title` fields. Result `url` and `api_url` follow the new metadata convention. `GET /services/<service_id>` verifies discovery and redirects (302). Expired IDs return 404. |
| Errors | JSON errors use `error.code` and `error.message`, with optional detail fields. Alpha Vantage quotas return HTTP 429 `UPSTREAM_RATE_LIMIT` for all services (S2/S3 used 503, while S1/S4/S5 used `RATE_LIMITED`). Provider failures use `UPSTREAM_FAILURE`, timeouts use `UPSTREAM_TIMEOUT`, and missing historical entitlement uses `HISTORY_UNAVAILABLE`. Validated domain failures retain their service-specific codes where they carry useful detail. |

## Verification and limitations

| Check | Result |
|---|---|
| Original baseline | 39 S2 tests and original eight-process HTTP suite passed before the refactor. |
| Refactored suite | 44 passed. Native tests cover all eight processes, both registry inventories, search, service pages, one year of fixture calculations, invalid inputs, rate limiting, a stalled provider and recovery, and each service's removal/restart with its peers still functioning. |
| Browser | A headless Chromium check verified discovery, form submission, result tables, JSON links and invalid-date errors on all five service pages at mobile width. |
| Compose | Docker Compose validated the local, sample floating-IP and fixture-overlay configurations. The Docker daemon could not run in the execution environment. Run `python -m tests.compose_smoke` on a Docker host to verify actual image builds, container startup and failover. |
| IBM Cloud and live data | VM deployment and live Alpha Vantage requests remain unverified. Run the remote browser smoke check with the group's key and measure the response-time and load targets on the VM. The S2 suite includes its original 100-iteration in-memory benchmark. |

The registries use separate in-memory inventories. A short discovery gap is possible during lease expiry or registry recovery, and loss of the VM takes down both registries. Deployment assumes one instance per stock service ID. There is no account or usage layer in this course demo, so provider quota is shared across requests using the same key. The lookup deadline bounds the provider wait in a running handler. End-to-end timing also depends on ingress, request queues, calculation time and VM load. Full historical data and S4's warm-up require provider coverage of the selected interval.

The course brief's core requirements describe dynamic provisioning and registry failover. Its final-report template also mentions pub/sub. This implementation uses the project's supplied HTTP registration, heartbeat and polling architecture.
