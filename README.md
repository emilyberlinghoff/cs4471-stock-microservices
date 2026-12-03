# CS4471 Group 11 · Stock Analytics

Five independent Flask stock services, a searchable consumer, and two HTTP service registries. Run the stack with Docker Compose on a local machine or the IBM Cloud VM.

## Run locally

Requires Docker Engine with Compose v2, or Docker Desktop running Linux containers. From the project root, copy the environment example and set your Alpha Vantage key in the copy.

```sh
cp .env.example .env
```

On Windows PowerShell, use `Copy-Item .env.example .env`. Then start the stack.

```sh
docker compose config --quiet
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

Every component exposes `GET /health`. Stock services also expose a browser page at `/` and metadata at `/service-info`. Use GET query parameters or POST a JSON object to the calculation path. See the [HTTP interfaces](docs/api.md) and [OpenAPI specification](docs/openapi.yaml) for inputs, result fields and error codes.

## IBM Cloud Ubuntu VM

We use an Ubuntu 24.04 LTS VM with 2 vCPUs, 8 GB RAM and 50 GB storage. Install Docker Engine and Compose v2, then attach the floating IP. Configure IBM Cloud VPC ingress for TCP 8080 and 5001–5005 from the demo audience and TCP 22 from the admin IP. The VM needs outbound DNS and HTTPS for image pulls, dependency installation and Alpha Vantage. Keep ports 5000 and 5006 private. [Docker Engine installation](https://docs.docker.com/engine/install/ubuntu/) · [IBM Cloud VPC setup](https://cloud.ibm.com/docs/vpc?topic=vpc-creating-a-vpc-using-the-ibm-cloud-console)

Copy the project to the VM, then run the local setup commands there. In `.env`, set `PUBLIC_HOST` to the floating IPv4 address or public DNS name, set the API key, and set `ALPHA_VANTAGE_OUTPUTSIZE` for that key's access. Keep the key in `.env` and restrict access with `chmod 600 .env`. Open `http://<floating-ip>:8080` from another machine and confirm the stock links use that host.

| Setting | Purpose |
|---|---|
| `PUBLIC_HOST`, `PUBLIC_SCHEME` | Construct all browser URLs. Defaults are `localhost` and `http`. Use `https` if TLS is configured at an ingress that serves the advertised addresses. |
| `CONSUMER_PUBLIC_URL`, `S1_PUBLIC_URL`–`S5_PUBLIC_URL` | Optional browser-reachable base URL overrides by component. Supply origins without calculation paths, query strings or fragments. |
| `ALPHA_VANTAGE_API_KEY`, `ALPHA_VANTAGE_OUTPUTSIZE` | Provider credential and history depth. |
| `ALPHA_VANTAGE_URL` | Defaults to the provider's HTTPS query endpoint. Tests set it to a fixture server. |
| `EXCHANGE_CALENDAR`, `DATA_AVAILABILITY_LAG_MINUTES` | S2/S3 completed-session policy. Defaults are `XNYS` and 240 minutes after exchange close. |
| `PORT`, `SERVICE_PUBLIC_URL`, `REGISTRY_URLS` | Runtime settings supplied by Compose. When running Python directly, `PORT` can override the listener and `REGISTRY_URLS` can override the ordered local registry URLs. |

### Updating an existing deployment

Place the verified source in the existing deployment directory and preserve its `.env` and Compose project name. Build only the affected images while the current containers continue serving. Replace one component at a time, checking discovery and health before moving to the next. These commands replace S3.

```sh
docker compose config --quiet
docker compose build s3-volatility
docker compose up -d --no-deps --wait s3-volatility
docker compose ps
curl -fsS http://localhost:5003/health
curl -fsS http://localhost:8080/api/services
```

For a shared-code update, use `docker compose build` once, then use the `up --no-deps --wait` command for each affected component separately. Update the backup registry first, confirm its inventory has all five live leases, then repeat for the primary. Inspect each private inventory over its Compose network, for example:

```sh
docker compose exec -T registry-backup python -c "from urllib.request import urlopen; print(urlopen('http://127.0.0.1:5006/services').read().decode())"
```

Each replaced service has a brief restart window. The other stock services continue to serve. After the rollout, confirm the five links and their advertised origins from the public consumer page.

## Architecture

The browser discovers services through the consumer and then calls the selected stock service directly. Each stock service packages its own Python code and independently renews leases with both registries. The consumer prefers the primary and switches automatically when a discovery attempt fails. See [architecture and limitations](docs/architecture.md) for the deployment, lease, recovery and provider policies.

## Repository

| Path | Contents |
|---|---|
| `consumer/` | Directory, search and redirects |
| `registry/` | Shared primary/backup registry implementation |
| `services/s1_history/`, `s2_returns/`, `s3_volatility/`, `s4_moving_averages/`, `s5_comparison/` | Service-local Flask entry points, calculations and dependency requirements under `services/` |
| `common/` | Configuration, HTTP, errors, leases, provider client, calendar adapters, templates and static assets |
| `deploy/Dockerfile`, `docker-compose.yml`, `.env.example` | Images, runtime topology and deployment settings |
| `tests/` | Service and infrastructure tests, process and Compose integration, quality benchmarks and supplementary load runners |
| `docs/` | Architecture, API contracts, requirements traceability, verification results and changelog |

## Run without Docker and test

Use Python 3.12. From the project root on Ubuntu or another POSIX shell:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

On Windows PowerShell:

```powershell
py -3.12 -m venv .venv
& .venv/Scripts/python.exe -m pip install -r requirements-dev.txt
& .venv/Scripts/python.exe -m pytest -q
```

The complete suite includes an eight-process localhost integration check with deterministic simulated daily data. Run just that check with `python -m tests.test_system_http`. See [verification](docs/verification.md) for independent commands, results, and the IBM Cloud acceptance procedure.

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

Native runs bind to loopback. In PowerShell, start the backup in its own shell with `$env:PORT = '5006'; python -m registry.app`. Containers set `BIND_HOST=0.0.0.0` for their internal network, and Compose publishes only the six public ports.

For the container acceptance rehearsal, run `python -m tests.compose_smoke` with Compose v2.24.4 or newer. This starts and tears down its own project with a simulated provider and temporary loopback port bindings, so the public demo ports stay available. Keep live Alpha Vantage verification separate from the automated workloads.

Dependencies include [Flask](https://flask.palletsprojects.com/), [Waitress](https://docs.pylonsproject.org/projects/waitress/), [Requests](https://requests.readthedocs.io/), [exchange-calendars](https://github.com/gerrymanoim/exchange_calendars) and [pandas-market-calendars](https://pandas-market-calendars.readthedocs.io/).
