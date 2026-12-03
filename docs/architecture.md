# Architecture

Group 11 runs five Flask stock services, a consumer, and two instances of the same registry application. The browser searches and follows a redirect through the consumer, then calls the selected stock service directly. Each stock service fetches its own Alpha Vantage daily historical data. Shared Python modules and templates are copied into each image as local files.

```mermaid
flowchart LR
    Browser -->|Search and follow redirect| Consumer
    Browser -->|Calculate| Stock[Stock services S1–S5]
    subgraph VM["IBM Cloud VM"]
      Consumer -->|Discover first| Primary[Primary registry]
      Consumer -->|Discover on primary failure| Backup[Backup registry]
      Stock -->|Register and renew| Primary
      Stock -->|Register and renew| Backup
    end
    Stock -->|Daily closes| AlphaVantage[Alpha Vantage]
```

| View | Implementation |
|---|---|
| Modules | `services/` contains each Flask entry point and calculation. `common/` provides HTTP, configuration, provider transport, lease renewal and UI assets. Returns and volatility share completed-session loading. The registry and consumer have separate entry points. |
| Deployment | A multi-stage Dockerfile installs base dependencies and copies `common/`. Each stock image installs the selected service's dependencies and includes only its package. Compose runs eight unprivileged containers with liveness checks. The consumer and stock ports are published. Registry ports are exposed only on the Compose network. |
| Availability | Each stock service has one independent registration loop per registry. On startup it sends metadata, and about every three seconds it renews by service ID. A missing lease triggers registration. Each registry prunes records at ten seconds from the last renewal. The consumer tries the primary on each discovery request and uses the backup when the primary fails. On startup, a registry advertises liveness immediately and returns 503 for discovery for about five seconds so leases can repopulate. |
| Failure handling | A provider lookup has an 11-second outer wait, a response-size bound, and up to one retry for transport failures or HTTP 5xx. Compact requests are paced at 1.1-second intervals within each process. S5 launches symbol lookups concurrently and bounds the batch with a shared 12-second wait before validating the histories and constructing the response. Stock endpoints return structured errors. |
| Performance | QR1 measures calculation and JSON serialization with in-memory input. QR2 includes provider transfer, retries, compact pacing and calculation under one in-progress request per stock service. HTTP queueing under concurrent workloads is measured separately. |

The assignment's final-report outline mentions pub/sub. The implemented architecture uses HTTP registration, heartbeat renewal and discovery, as documented in the project plan.

## Limitations and trade-offs

- Alpha Vantage documents 25 requests per day for standard free access, with exceptions for verified open-source or educational projects. Free access is subject to the provider's request-frequency rules and may return 429 even within the daily allowance. The application's 1.1-second compact pacing is enforced per process. Concurrent requests across stock containers, and processes using the same key elsewhere, share the account quota. [Alpha Vantage support](https://www.alphavantage.co/support/)
- Compact history gives about 100 recent trading observations. Full-year live calculations typically require access to the full daily dataset. S4 also needs up to 49 preceding sessions for its 50-day window. S1 treats a request starting before its earliest compact observation as outside coverage, including when that start falls on a non-trading day. [Alpha Vantage daily history](https://www.alphavantage.co/documentation/#daily)
- The registries hold independent inventories in memory. Removing a stock process leaves its last record visible until the lease expires. Both registries currently run on one VM, and a VM outage affects both registries and all stock services.
- The demo uses public HTTP and has no production authentication or HTTPS. It deploys one instance per stock service ID. Replacing a service can briefly interrupt that service while its replacement starts.
- Local fixture tests establish behavior with controlled responses. The selected IBM Cloud VM and live provider entitlements require their own acceptance evidence. The 15-second requirement applies to the documented one-request workload. Resource contention, ingress and queueing can alter client-observed timing outside that workload.
