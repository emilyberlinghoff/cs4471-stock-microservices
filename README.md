# cs4471-stock-microservices
A microservices-based stock analysis application developed for CS4471 Software Architectures at Western University.

## S1 stock price history and service discovery

From PowerShell, set your Alpha Vantage key and start the services and registries.

```powershell
$env:ALPHA_VANTAGE_API_KEY = "your-key"
docker compose -f compose.gordon.yaml --profile registry up --build
```

Open the discovery GUI at http://localhost:5080 or S1 at http://localhost:5011.
If the team registries are already running on ports 5000 and 5002, omit `--profile registry`.
S1 requests full daily history by default. Set `ALPHA_VANTAGE_OUTPUTSIZE` to `compact` for recent prices on accounts without full-history access.

For local Python development, install dependencies with `py -m pip install -r requirements-gordon.txt`.
Run `py s1_app.py` and `py consumer_app.py` in separate terminals.
Run the tests with `py -m unittest discover -s tests -v`.

Example API request: `GET /api/v1/stock-history?symbol=IBM&start_date=2026-01-02&end_date=2026-01-06`.
