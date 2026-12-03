# Verification and acceptance

## Reproduce the checks

Run from the repository root. On Ubuntu 24.04, use `python3.12 -m venv .venv`, activate with `. .venv/bin/activate`, and run `python -m pip install -r requirements-dev.txt`. On Windows, use `py -3.12 -m venv .venv` and substitute `& .venv/Scripts/python.exe` for `python` in the installation and test commands.

| Category | Command |
|---|---|
| Full automated suite | `python -m pytest -q` |
| Fast suite with in-memory and scripted-provider coverage | `python -m pytest -q --ignore=tests/test_system_http.py` |
| Eight-process system integration and isolation metrics | `python -m pytest -q -s tests/test_system_http.py` |
| Production Compose model | `docker compose --env-file .env.example config --quiet` |
| QR1 calculation and serialization | `python -m tests.benchmark_calculation` |
| QR2, QR3 and ASR3 simulated cases | `python -m tests.quality_http` |
| Container QR4, QR5, ASR1 and ASR2 | `python -m tests.compose_smoke` |
| Supplementary HTTP loads | `python -m tests.load_http` |

Use `--workload discovery`, `--workload backup-discovery`, `--workload calculation --service S5`, or `--workload mixed` to run loads independently. Defaults are `--requests 100 --workers 10`. The runners create their own local fixture stack. The container runner needs Compose v2.24.4 or newer for test-only port overrides. The same commands run on Windows and on the IBM Cloud Ubuntu VM. [Compose override syntax](https://docs.docker.com/reference/compose-file/merge/#replace-value)

For IBM Cloud acceptance, use the team's Ubuntu 24.04 LTS VM configuration (2 vCPUs, 8 GB RAM, 50 GB storage) and save each command's output with the revision, environment and date. Run QR1 sequentially with no background test traffic. Execute QR2 and QR3 against their simulated provider with one request in progress per service. The local commands bind tests to loopback, and the Compose runner publishes temporary loopback ports rather than the demo's ports. For deployment and the separate public check, follow [the deployment instructions](../README.md#ibm-cloud-ubuntu-vm). A separately authorized live check should use a range and symbol count within the group's provider access and record any provider limits encountered.

## Local execution on December 2, 2026

The host ran Windows 11 build 26300, Python 3.12.10 and a Core i7-12800H with 20 logical processors. Container tests used Linux images on Docker Desktop, Docker Engine 29.9.3 and Compose 5.7.0. All automated provider calls used deterministic fixtures or scripted transports.

| Component | Tests passed |
|---|---:|
| S1 History | 11 |
| S2 Returns | 41 |
| S3 Volatility | 9 |
| S4 Moving Averages | 10 |
| S5 Comparison | 15 |
| Shared Alpha Vantage client | 22 |
| Consumer | 2 |
| Registry | 4 |
| Configuration and OpenAPI routing | 3 |
| Eight-process integration | 1 |
| **Total** | **118** |

The full suite passed in **107.67 s** with zero failures or skips. Service counts include two shared API cases per service. The 39 existing S2 tests and the prior end-to-end integration test remain in the suite. The benchmark, fault injection, container and load commands run separately from pytest.

### QR1 in-memory calculation

Acceptance requires at least 95 of 100 valid sequential operations within one second on the selected cloud platform, with data already in memory. Each local row used 100 requests, 300 prices per symbol, one request in progress, and included JSON serialization. S4 used 49 of its prices for warm-up and produced 251 requested rows. We independently checked output for all 800 requests. All had correct output, zero failures and **100/100 within one second** in each row. The local timing checks passed. IBM Cloud QR1 acceptance is pending.

| Service | Symbols | Wall (s) | Mean (ms) | Median (ms) | p95 (ms) | Max (ms) | Req/s |
|---|---:|---:|---:|---:|---:|---:|---:|
| S1 | 1 | 0.095 | 0.805 | 0.807 | 0.918 | 1.442 | 1,051.4 |
| S2 | 1 | 0.092 | 0.769 | 0.774 | 0.820 | 0.943 | 1,084.4 |
| S3 | 1 | 0.027 | 0.266 | 0.262 | 0.282 | 0.348 | 3,648.3 |
| S4 | 1 | 0.385 | 3.618 | 3.579 | 3.755 | 5.312 | 259.7 |
| S5 | 2 | 0.133 | 1.327 | 1.340 | 1.443 | 1.741 | 749.6 |
| S5 | 3 | 0.295 | 2.940 | 2.820 | 2.960 | 20.473 | 338.6 |
| S5 | 4 | 0.350 | 3.488 | 3.478 | 3.666 | 3.944 | 285.7 |
| S5 | 5 | 0.445 | 4.441 | 4.324 | 4.602 | 15.984 | 224.5 |

### QR2, QR3 and ASR3 simulated-provider HTTP

Acceptance requires a successful result or a structured error within 15 seconds, a live service after the injected failure, and a successful next valid request within 15 seconds after the provider recovers. Each service processed one HTTP request at a time. The compact fixture returned up to 100 observations per symbol and exercised real upstream HTTP, retries, pacing, calculation and serialization. S1–S4 used one symbol each. S5 used five for all cases.

Each service returned four correct HTTP 200 responses and two expected structured errors (502 for repeated upstream 503, 504 for the silent socket), so the HTTP success rate was 66.7% by design. All **30/30** outcomes met the 15-second target, and all five services recovered without restart. IBM Cloud QR2, QR3 and ASR3 acceptance is pending.

| Service | Wall (s) | Mean (ms) | Median (ms) | p95 / max (ms) | Req/s | Next valid request (ms) |
|---|---:|---:|---:|---:|---:|---:|
| S1 | 16.81 | 2,798 | 1,644 | 9,140 | 0.357 | 43 |
| S2 | 16.89 | 2,805 | 1,667 | 9,115 | 0.355 | 24 |
| S3 | 16.84 | 2,802 | 1,659 | 9,124 | 0.356 | 48 |
| S4 | 17.85 | 2,972 | 1,845 | 9,127 | 0.336 | 361 |
| S5 | 45.50 | 7,577 | 7,652 | 10,026 | 0.132 | 5,511 |

The delayed S5 scenario completed all five lookups in 8.70 s with 3.2 s of delay per upstream call. The transient S5 scenario completed ten compact attempts in 10.03 s. The unresponsive S5 batch returned its structured error in 9.86 s. Unit tests verified the exact compact interval with a controlled clock, including concurrent starts and retries.

### QR4, QR5, ASR1 and ASR2 lifecycle

The production Compose model passed validation and preserves public ports 5001–5005 and 8080. The local test overlay used temporary loopback mappings to the same container ports because the first run found host port 5005 already allocated. Docker inspection confirmed no published bindings for ports 5000 or 5006. All eight application containers and the simulated provider came up healthy in the second run. Each stock image contained `common/` and only the selected stock package.

Each selected stock container was stopped, removed and independently replaced. Both registries expired the removed lease and accepted its replacement. The other four stock containers, both registries and the consumer kept the same IDs and start times during every replacement. Example replacements are shown with abbreviated IDs and Toronto local time.

| Service | Original ID and time | Replacement ID and time |
|---|---|---|
| S1 | `468eff950c2f` 20:19:57 | `48e5c22f011b` 20:20:22 |
| S2 | `aee2d443d716` 20:19:56 | `b06ec0a6caf` 20:20:43 |
| S3 | `aa837f5a24b6` 20:19:56 | `55b1d0420439` 20:21:05 |
| S4 | `f56288ad9605` 20:19:57 | `e97cf443b808` 20:21:27 |
| S5 | `b5f69f83ed88` 20:19:56 | `7fd785f7fa9d` 20:21:50 |

For each removed service, both rehearsals ran eight successful peer calculations: four after stopping the selected service and four after discovery removed it. All **40/40 per environment** returned the expected full-mode fixture results within 15 seconds, from one year's date range. Peer requests used one symbol, or two for S5. Wall time includes waiting for lease expiry.

| Removed | Environment | Wall (s) | Mean (ms) | Median (ms) | p95 / max (ms) | Req/s |
|---|---|---:|---:|---:|---:|---:|
| S1 | Native processes | 13.07 | 174.6 | 111.2 | 450.0 | 0.612 |
| S2 | Native processes | 12.88 | 226.0 | 227.8 | 422.0 | 0.621 |
| S3 | Native processes | 13.50 | 211.5 | 204.5 | 388.9 | 0.592 |
| S4 | Native processes | 12.28 | 98.7 | 56.8 | 375.2 | 0.652 |
| S5 | Native processes | 13.86 | 62.6 | 34.7 | 158.2 | 0.577 |
| S1 | Compose | 10.38 | 76.5 | 68.5 | 169.8 | 0.770 |
| S2 | Compose | 9.50 | 79.9 | 75.8 | 157.5 | 0.842 |
| S3 | Compose | 9.82 | 93.4 | 88.4 | 167.0 | 0.815 |
| S4 | Compose | 10.65 | 52.8 | 26.1 | 154.9 | 0.751 |
| S5 | Compose | 11.71 | 45.2 | 24.6 | 137.1 | 0.683 |

The registry outage switched discovery to backup, permitted expiry and new registration while primary was down, and restored the full primary inventory after restart. The native run exercised this for each stock service and the container run repeated the failover scenario with S3. These lifecycle checks passed locally.

### Supplementary HTTP workloads

Each workload used 100 requests and 10 workers. Discovery checked five registered services. The runner restored the primary inventory after outage discovery. Calculation used five symbols per S5 request. The mixed workload divided 100 requests equally across S1–S5, with one symbol per S1–S4 request and five per S5 request. The full-mode fixture supplied 334 observations per looked-up symbol, including dates outside the requested year for S4 warm-up. Every workload had **100/100 successes and zero failures**. The 15-second column is informational for concurrent calculations. Discovery has no spreadsheet deadline.

| Workload | Wall (s) | Mean (ms) | Median (ms) | p95 (ms) | Max (ms) | Req/s | ≤15 s |
|---|---:|---:|---:|---:|---:|---:|---:|
| Primary discovery | 0.156 | 14.1 | 12.9 | 27.0 | 33.0 | 641.69 | — |
| Backup discovery during primary failure | 26.255 | 2,503.2 | 2,033.1 | 4,025.5 | 4,040.1 | 3.81 | — |
| S5 calculation | 14.568 | 1,444.5 | 1,200.5 | 2,687.1 | 3,482.9 | 6.86 | 100/100 |
| Mixed S1–S5 calculation | 4.607 | 450.6 | 63.4 | 1,433.9 | 1,928.5 | 21.71 | 100/100 |

The consumer attempts primary discovery on each request, so the failed primary lookup contributed to backup response times. Percentiles in these locally measured tables use the nearest-rank convention.

## Previous IBM Cloud observations

The supplied `test-results.txt` records **44 passed in 73.22 s** on the earlier Ubuntu deployment. The group additionally reported eight healthy containers, public accessibility, five registered services, live-path Alpha Vantage pacing correction and retesting, service expiry and re-registration, and primary failover and recovery including removal and registration during the outage. The earlier discovery workload reported **100/100 successes at 10 workers** in 0.612 s (163.4 req/s), with mean 57 ms, median 38 ms, p95 223 ms and maximum 254 ms. These results describe the previous revision.

## Traceability and open evidence

The [requirements traceability matrix](requirements-traceability.csv) includes all 77 FRs, 25 QRs and three ASRs from the original project plan, with source cells and executable test references. It records 88 passed and 17 partially verified. The partial rows cover QR1–QR3 and ASR3 pending IBM Cloud evidence, plus S1 FR3.2's compact boundary limitation. Each marker in the matrix refers to this revision's local evidence. The updated version's cloud acceptance and public live-provider verification remain open.

The targeted code review corrected Unicode ticker normalization and registry metadata validation. The provider classification fix from the baseline now has a regression case using a representative response that mentions both quota and premiums. The available baseline log contains the test outcomes, with no verbatim provider response. We checked Git exclusions for environment files, virtual environments, caches and local references, and scanned for common credential patterns. See the [changelog](changelog.md) and [remaining architecture limitations](architecture.md#limitations-and-trade-offs).
