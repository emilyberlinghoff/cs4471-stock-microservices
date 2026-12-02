# CS4471 Group 11 · Stock Analytics

Five independent Flask stock services, a searchable consumer, and two HTTP service registries. Run the stack with Docker Compose on a local machine or the IBM Cloud VM.

## Run locally

Requires Docker Engine with Compose v2, or Docker Desktop running Linux containers. From the extracted project directory:

```sh
cp .env.example .env
# Set ALPHA_VANTAGE_API_KEY in .env.
docker compose up -d --build --wait
```

Open [the service directory](http://localhost:8080), search by name or description, and click a result to open the service's page. Each page displays results and links to its JSON response. Discovery and service health work with an empty API key. Calculations require an Alpha Vantage key. The default `full` history requires premium Alpha Vantage access. With a free key, use `ALPHA_VANTAGE_OUTPUTSIZE=compact` and select an interval within the most recent 100 observations. [Alpha Vantage daily data documentation](https://www.alphavantage.co/documentation/#daily)

```sh
docker compose ps
docker compose logs -f consumer
docker compose down
```

## Ports and interfaces

| Component | Port | Interface |
|---|---:|---|
| Primary registry | 5000, private | `POST /register`, `POST /heartbeat`, `GET /services?q=...` |
| S1 Stock Price History | 5001 | `/api/v1/stock-history` |
| S2 Stock Returns | 5002 | `/api/v1/stock-returns` |
| S3 Stock Volatility | 5003 | `/api/v1/volatility` |
| S4 Moving Averages | 5004 | `/api/v1/moving-averages` |
| S5 Stock Comparison | 5005 | `/api/v1/comparison` |
| Backup registry | 5006, private | Same interface as primary |
| Consumer | 8080 | `/`, `/api/services?q=...`, `/services/<service_id>` |

Every component exposes `GET /health`. The stock services also expose a page at `/` and metadata at `/service-info`. Calculate via GET query parameters or a POST JSON object. S1–S4 take `symbol`, `start_date` and `end_date` (inclusive, YYYY-MM-DD). S3 also accepts `ticker`. S4 and S5 accept an optional `exchange` (default `NYSE`). S5 takes 2–5 distinct `symbols` as a comma-separated query value or a JSON array. Its POST also accepts `exchanges`, a map from requested symbols to calendars. The original S3–S5 calculation paths remain aliases. See the [S2 OpenAPI file](docs/s2-openapi.yaml) and [contract changes](docs/REFACTOR.md#api-contract-changes).

## IBM Cloud Ubuntu VM

On the Ubuntu 24.04 VM, install Docker Engine and the Compose plugin. Attach the floating IP. Configure the IBM Cloud VPC security group to allow inbound TCP 8080 and 5001–5005 from the demo audience, and SSH on 22 from your admin IP. The VM needs outbound DNS and HTTPS for image pulls, dependency installation and Alpha Vantage. Keep 5000 and 5006 private. [Docker Engine installation](https://docs.docker.com/engine/install/ubuntu/) · [IBM Cloud VPC setup](https://cloud.ibm.com/docs/vpc?topic=vpc-creating-a-vpc-using-the-ibm-cloud-console)

Copy the project to the VM, then run the local setup commands there. In `.env`, set `PUBLIC_HOST` to the floating IPv4 address or public DNS name, set the API key, and set `ALPHA_VANTAGE_OUTPUTSIZE` for that key's access. Keep the key in `.env` and restrict access with `chmod 600 .env`. Open `http://<floating-ip>:8080` from another machine and confirm the stock links use that host.

| Setting | Purpose |
|---|---|
| `PUBLIC_HOST`, `PUBLIC_SCHEME` | Construct all browser URLs. Defaults are `localhost` and `http`. Use `https` if TLS is configured at an ingress that serves the advertised addresses. |
| `CONSUMER_PUBLIC_URL`, `S1_PUBLIC_URL`–`S5_PUBLIC_URL` | Optional browser-reachable base URL overrides by component. Supply origins without calculation paths, query strings or fragments. |
| `ALPHA_VANTAGE_API_KEY`, `ALPHA_VANTAGE_OUTPUTSIZE` | Provider credential and history depth. |
| `ALPHA_VANTAGE_URL` | Defaults to the provider's HTTPS query endpoint. Tests set it to a fixture server. |
| `EXCHANGE_CALENDAR`, `DATA_AVAILABILITY_LAG_MINUTES` | S2/S3 completed-session policy. Defaults are `XNYS` and 240 minutes after exchange close. |
| `PORT`, `SERVICE_PUBLIC_URL`, `REGISTRY_URLS` | Runtime settings supplied by Compose. When running Python directly, `PORT` can override the listener and `REGISTRY_URLS` can override the ordered local registry URLs. |

Redeploy one service independently with `docker compose up -d --build --no-deps s3-volatility` (substitute its Compose service name).

## Architecture

The browser uses the consumer to discover live services, then connects directly to the selected stock service. Each stock service calls Alpha Vantage independently. Each service image packages the shared Python code locally and contains only its own stock service package. All components use a single threaded WSGI process per container.

Each stock service maintains a separate registration loop per registry. It publishes its metadata on startup and sends heartbeats about every three seconds. If a registry loses the record or restarts, the next rejected heartbeat triggers registration. Each registry leases records for ten seconds after the most recent successful registration or heartbeat. Expired entries are pruned during registry requests and cannot be discovered. The consumer tries the primary first and fails over to the backup if discovery fails. A restarting registry answers liveness immediately and returns 503 on discovery for five seconds while its inventory repopulates.

## Repository

| Path | Contents |
|---|---|
| `consumer/` | Directory, search and redirects |
| `registry/` | Shared primary/backup registry implementation |
| `services/s1_history/`, `s2_returns/`, `s3_volatility/`, `s4_moving_averages/`, `s5_comparison/` | Service-local Flask entry points, calculations and dependency requirements under `services/` |
| `common/` | Configuration, HTTP, errors, leases, provider client, calendar adapters, templates and static assets |
| `deploy/Dockerfile`, `docker-compose.yml`, `.env.example` | Images, runtime topology and deployment settings |
| `tests/` | Returns unit/API tests, registry/configuration checks, process integration and Compose smoke test |
| `docs/` | Refactoring notes, S2 OpenAPI and HTTP client example |

## Run without Docker and test

Use Python 3.12. From the project root:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The suite starts eight separate localhost application processes with a deterministic Alpha Vantage-compatible HTTP fixture. It exercises search, calculations, provider failures and stopped/restarted components. Run it by itself with `python -m tests.test_system_http`.

For manual use, export your provider key and optionally `ALPHA_VANTAGE_OUTPUTSIZE` in the service shells. Run these commands from the project root in separate terminals:

```sh
python -m registry.app
PORT=5006 python -m registry.app
python -m consumer.app
python -m services.s1_history.app
python -m services.s2_returns.app
python -m services.s3_volatility.app
python -m services.s4_moving_averages.app
python -m services.s5_comparison.app
```

S4 and S5 also expose their original command-line calculations using `python -m services.s4_moving_averages.service --help` and `python -m services.s5_comparison.service --help`.

Native runs bind to loopback. Containers set `BIND_HOST=0.0.0.0` for their internal network, and Compose publishes only the six public ports.

For an isolated Docker smoke test, stop any stack using the demo ports, activate the Python environment above, and run `python -m tests.compose_smoke`. It starts a dedicated Compose project with a local data fixture, checks all eight application containers, and tears down that project. For acceptance, also run the app on the VM with the group's real key and confirm the stock pages from a remote browser. See [verification and limitations](docs/REFACTOR.md#verification-and-limitations).

Dependencies include [Flask](https://flask.palletsprojects.com/), [Waitress](https://docs.pylonsproject.org/projects/waitress/), [Requests](https://requests.readthedocs.io/), [exchange-calendars](https://github.com/gerrymanoim/exchange_calendars) and [pandas-market-calendars](https://pandas-market-calendars.readthedocs.io/).
