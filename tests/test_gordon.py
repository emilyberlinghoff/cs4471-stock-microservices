import io
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import ExitStack, contextmanager
from datetime import date, timedelta
from unittest.mock import patch
from urllib.parse import urlsplit

from flask import Flask, request
from werkzeug.serving import make_server, WSGIRequestHandler

from consumer_app import create_app as consumer_app
from s1_app import create_app, metadata
from s1_history import AlphaVantageClient, history
from shared.api import ServiceError
from shared.http import TransportError, request_json
from shared.registry import Registration, RegistryClient, normalize_services


class Prices:
    def __init__(self, data=None):
        self.data = data if data is not None else {
            "2026-01-06": {"4. close": "101.12345"},
            "2026-01-02": {"4. close": "100.00001"},
            "2026-01-05": {"4. close": "102"}}

    def fetch(self, symbol):
        return self.data


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app(Prices()).test_client()
        self.params = {"symbol": "ibm", "start_date": "2026-01-01", "end_date": "2026-01-06"}

    def test_sorted_prices_and_rounding(self):
        data = self.client.get("/api/v1/stock-history", query_string=self.params).json
        self.assertEqual(data["symbol"], "IBM")
        self.assertEqual(data["effective_start_date"], "2026-01-02")
        self.assertEqual(data["observations"], [
            {"date": "2026-01-02", "close": 100.0},
            {"date": "2026-01-05", "close": 102.0},
            {"date": "2026-01-06", "close": 101.1235}])

    def test_post_matches_get(self):
        self.assertEqual(self.client.post("/api/v1/stock-history", json=self.params).json,
                         self.client.get("/api/v1/stock-history", query_string=self.params).json)

    def test_invalid_inputs(self):
        for field, value in [("symbol", ""), ("symbol", []), ("start_date", "20260101"),
                             ("start_date", "2026-02-30"), ("start_date", "2026-02-01"),
                             ("end_date", "2999-01-01"), ("end_date", None)]:
            with self.subTest(field=field, value=value):
                result = self.client.post("/api/v1/stock-history", json={**self.params, field: value})
                self.assertEqual(result.status_code, 400)
                self.assertIn("code", result.json["error"])

    def test_missing_fields(self):
        for field in self.params:
            values = self.params.copy()
            del values[field]
            self.assertEqual(self.client.post("/api/v1/stock-history", json=values).status_code, 400)

    def test_invalid_prices(self):
        for price in ("NaN", "Infinity", "-1", "0", None, True, "hello"):
            with self.subTest(price=price), self.assertRaises(ServiceError) as error:
                history("IBM", "2026-01-01", "2026-01-06",
                        Prices({"2026-01-02": {"4. close": price}}))
            self.assertEqual(error.exception.code, "INVALID_DATA")

    def test_weekend_has_no_data(self):
        with self.assertRaises(ServiceError) as error:
            history("IBM", "2026-01-03", "2026-01-04", Prices())
        self.assertEqual(error.exception.code, "UNAVAILABLE_DATA")

    def test_outside_range_invalid_price_ignored(self):
        result = history("IBM", "2026-01-05", "2026-01-06", Prices({
            "2026-01-02": {"4. close": "bad"}, "2026-01-05": {"4. close": "100"}}))
        self.assertEqual(len(result["observations"]), 1)

    def test_compact_truncation(self):
        provider = Prices()
        provider.outputsize = "compact"
        with self.assertRaises(ServiceError) as error:
            history("IBM", "2025-01-01", "2026-01-06", provider)
        self.assertEqual(error.exception.code, "INSUFFICIENT_DATA")

    def test_bad_http_inputs(self):
        for body in ("[]", "null", "{"):
            self.assertEqual(self.client.post("/api/v1/stock-history", data=body,
                                              content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get("/api/v1/stock-history?symbol=A&symbol=B").status_code, 400)
        self.assertEqual(self.client.post("/api/v1/stock-history", json={**self.params, "extra": 1}).status_code, 400)

    def test_http_errors_keep_headers(self):
        response = self.client.delete("/api/v1/stock-history")
        self.assertEqual(response.status_code, 405)
        self.assertIn("GET", response.headers["Allow"])
        self.assertIn("error", response.json)
        response = self.client.post("/api/v1/stock-history", data="x" * 17000,
                                    content_type="application/json")
        self.assertEqual(response.status_code, 413)

    def test_pages_and_metadata(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/health").json["service_id"], "S1")
        self.assertIn("description", self.client.get("/service-info").json)

    def test_processing_300_prices(self):
        start = date(2024, 1, 1)
        provider = Prices({(start + timedelta(days=i)).isoformat(): {"4. close": "123.45678"}
                           for i in range(300)})
        client = create_app(provider).test_client()
        durations = []
        for _ in range(100):
            before = time.monotonic()
            response = client.get("/api/v1/stock-history?symbol=IBM&start_date=2024-01-01&end_date=2024-12-31")
            durations.append(time.monotonic() - before)
            self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(sum(value < 1 for value in durations), 95)


class UpstreamTests(unittest.TestCase):
    def test_provider_errors(self):
        cases = [({"Note": "limit"}, "RATE_LIMITED"),
                 ({"Information": "premium access"}, "UPSTREAM_ERROR"),
                 ({"Error Message": "bad symbol"}, "UNKNOWN_SYMBOL"),
                 ({"Information": "rate limit"}, "RATE_LIMITED"),
                 ({}, "UNAVAILABLE_DATA"), ([], "UPSTREAM_ERROR")]
        for payload, code in cases:
            with self.subTest(code=code), self.assertRaises(ServiceError) as error:
                AlphaVantageClient("test", transport=lambda *a, **kw: payload).fetch("IBM")
            self.assertEqual(error.exception.code, code)

    def test_timeout_then_recovery(self):
        responses = [TransportError(504), {"Time Series (Daily)": Prices().data}]
        def transport(*args, **kwargs):
            result = responses.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        client = create_app(AlphaVantageClient("secret", transport=transport)).test_client()
        url = "/api/v1/stock-history?symbol=IBM&start_date=2026-01-01&end_date=2026-01-06"
        self.assertEqual(client.get(url).status_code, 504)
        self.assertEqual(client.get(url).status_code, 200)

    def test_missing_key(self):
        with self.assertRaises(ServiceError) as error:
            AlphaVantageClient("").fetch("IBM")
        self.assertEqual(error.exception.status, 503)

    def test_transport_deadline(self):
        def slow(*args, **kwargs):
            time.sleep(.15)
            raise TimeoutError()
        with patch("urllib.request.urlopen", side_effect=slow):
            before = time.monotonic()
            with self.assertRaises(TransportError) as error:
                request_json("https://example.test", timeout=.02)
            self.assertLess(time.monotonic() - before, .12)
            self.assertEqual(error.exception.status, 504)
        time.sleep(.16)


class RegistryTests(unittest.TestCase):
    record = {"service_id": "S1", "name": "History", "description": "Daily prices",
              "url": "http://localhost:5011"}

    def test_backup_on_primary_failure(self):
        calls = []
        def transport(url, **kwargs):
            calls.append(url)
            if url.startswith("http://primary"):
                raise TransportError()
            return {"services": [self.record]}
        registry = RegistryClient(["http://primary", "http://backup"], transport)
        response = consumer_app(registry).test_client().get("/api/services?q=prices")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["registry"], "http://backup")
        self.assertEqual(len(response.json["services"]), 1)
        self.assertEqual(len(calls), 2)

    def test_no_stale_results_after_removal(self):
        responses = [[self.record], []]
        registry = RegistryClient(["http://primary"], lambda *a, **kw: responses.pop(0))
        client = consumer_app(registry).test_client()
        self.assertEqual(len(client.get("/api/services").json["services"]), 1)
        self.assertEqual(client.get("/api/services").json["services"], [])

    def test_both_registries_down(self):
        def unavailable(*args, **kwargs):
            raise TransportError()
        client = consumer_app(RegistryClient(["http://p", "http://b"], unavailable)).test_client()
        self.assertEqual(client.get("/api/services").status_code, 503)
        self.assertEqual(client.get("/").status_code, 200)

    def test_unsafe_links_removed(self):
        self.assertEqual(normalize_services([{**self.record, "url": "javascript:alert(1)"}]), [])

    def test_register_heartbeat_and_remove_both(self):
        primary_started = threading.Event()
        backup_registered = threading.Event()
        urls = ["http://p", "http://b"]
        calls = {url: [] for url in urls}

        def transport(url, **kwargs):
            base, path = url.rsplit("/", 1)
            calls[base].append((path, kwargs["payload"]))
            if base == urls[0] and path == "register":
                primary_started.set()
                if not backup_registered.wait(2):
                    raise TransportError(504)
            if base == urls[1] and path == "register":
                backup_registered.set()

        lifecycle = Registration(RegistryClient(urls, transport), self.record)
        lifecycle.start()
        try:
            self.assertTrue(primary_started.wait(1))
            self.assertTrue(backup_registered.wait(1))
            deadline = time.monotonic() + 5
            while any(len(records) < 2 for records in calls.values()) and time.monotonic() < deadline:
                time.sleep(.02)
        finally:
            lifecycle.stop()
        for records in calls.values():
            identity = {"service_id": "S1"}
            self.assertEqual(records, [("register", self.record), ("heartbeat", identity),
                                       ("deregister", identity)])

    def test_invalid_primary_payload_fails_over(self):
        registry = RegistryClient(["http://p", "http://b"],
                                  lambda url, **kw: None if url.startswith("http://p") else [])
        self.assertEqual(registry.discover(), ([], "http://b"))


@contextmanager
def serve(app, apps=None):
    if apps is not None:
        url = f"http://app-{len(apps)}.test"
        apps[url] = app.test_client()
        try:
            yield url
        finally:
            del apps[url]
        return

    class QuietHandler(WSGIRequestHandler):
        def log_request(self, *args):
            pass

    server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=QuietHandler)
    worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .05})
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


class IntegrationTests(unittest.TestCase):
    def test_discover_call_fail_over_and_remove(self):
        apps = {}

        def open_wsgi(req, timeout):
            if isinstance(req, str):
                req = urllib.request.Request(req)
            parts = urlsplit(req.full_url)
            client = apps.get(f"{parts.scheme}://{parts.netloc}")
            if client is None:
                raise urllib.error.URLError("registry offline")
            response = client.open(parts.path or "/", query_string=parts.query, method=req.get_method(),
                                   headers=dict(req.header_items()), data=req.data)
            if response.status_code >= 400:
                raise urllib.error.HTTPError(req.full_url, response.status_code,
                                             response.status, response.headers, None)
            return io.BytesIO(response.data)

        with patch("urllib.request.urlopen", side_effect=open_wsgi):
            self.exercise_discovery(apps)

    def test_loopback_discovery(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            try:
                socket.create_connection(listener.getsockname(), timeout=1).close()
            except PermissionError as error:
                self.skipTest(f"Loopback connections blocked: {error}")
        self.exercise_discovery()

    def exercise_discovery(self, apps=None):
        def registry_fixture():
            app = Flask(__name__)
            records = {}

            @app.post("/register")
            def register():
                item = request.get_json()
                records[item["service_id"]] = item
                return "", 204

            @app.get("/services")
            def discover():
                return {"services": list(records.values())}

            @app.post("/heartbeat")
            def heartbeat():
                return "", 204 if request.json["service_id"] in records else 404

            @app.post("/deregister")
            def remove():
                records.pop(request.json["service_id"], None)
                return "", 204

            return app

        with ExitStack() as stack:
            primary_server = stack.enter_context(ExitStack())
            primary = primary_server.enter_context(serve(registry_fixture(), apps))
            backup = stack.enter_context(serve(registry_fixture(), apps))
            registry = RegistryClient([primary, backup])
            consumer = stack.enter_context(serve(consumer_app(registry), apps))
            service = stack.enter_context(serve(create_app(Prices()), apps))
            registration = Registration(registry, {**metadata(), "url": service})
            with ExitStack() as running:
                registration.start()
                running.callback(registration.stop)
                for url in registry.urls:
                    deadline = time.monotonic() + 2
                    while not request_json(url + "/services")["services"]:
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.02)
                response = request_json(consumer + "/api/services?q=history")
                self.assertEqual(response["registry"], primary)
                selected = response["services"][0]["url"]
                with urllib.request.urlopen(selected, timeout=2) as page:
                    self.assertIn(b"Stock price history", page.read())
                primary_server.close()
                response = request_json(consumer + "/api/services?q=history")
                self.assertEqual(response["registry"], backup)
                self.assertEqual(response["services"][0]["url"], selected)
                data = request_json(selected + "/api/v1/stock-history", method="POST",
                                    payload={"symbol": "IBM", "start_date": "2026-01-02",
                                             "end_date": "2026-01-06"})
                self.assertEqual(len(data["observations"]), 3)
            self.assertEqual(request_json(consumer + "/api/services")["services"], [])


if __name__ == "__main__":
    unittest.main()

