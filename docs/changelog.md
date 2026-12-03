# Verification changes

- Added dedicated unit and API coverage for history, volatility, moving averages and comparison. Retained the existing returns tests and covered shared API cases with the real calculation routes.
- Added provider transport, pacing, retry and classification regression tests, and consumer discovery and registry lease tests.
- Added QR1 and QR2/QR3 runners, supplementary HTTP load workloads and stronger process and Compose lifecycle checks.
- Reject non-ASCII stock symbols before normalization. Uppercasing previously converted some invalid symbols into valid ASCII tickers. S5 validation identifies the supplied invalid symbol when available.
- Validate registry metadata before defaulting a missing or empty name. Invalid false-valued names were previously accepted, and invalid descriptions were attributed to the name field.
- Consolidated the API spec, documented deployment and verification, and added requirements traceability. Excluded local references and common generated files from Git and the production Docker build context.
- OpenAI Codex assisted with requirements comparison, test and documentation authoring, scoped code fixes and local verification for this revision.
