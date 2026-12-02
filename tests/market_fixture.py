"""Deterministic Alpha Vantage-compatible data for integration tests."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import exchange_calendars


def histories_for_test():
    dates = exchange_calendars.get_calendar("XNYS").sessions_in_range("2024-09-01", "2025-12-31")
    return {
        symbol: {str(day.date()): {"4. close": str(100 + index * slope)} for index, day in enumerate(dates)}
        for symbol, slope in [("IBM", 1), ("MSFT", 2)]
    }


def provider_handler(histories):
    class Provider(BaseHTTPRequestHandler):
        limited = False

        def do_GET(self):
            symbol = parse_qs(urlsplit(self.path).query).get("symbol", [""])[0]
            if symbol == "STALL":
                # A quiet socket exercises the network-inactivity and overall lookup bounds.
                time.sleep(20)
                return
            if self.limited:
                payload = {"Note": "Rate limit reached"}
            elif symbol in histories:
                payload = {"Meta Data": {"2. Symbol": symbol}, "Time Series (Daily)": histories[symbol]}
            else:
                payload = {"Error Message": "Invalid API call. Please retry."}
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Provider


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 8090), provider_handler(histories_for_test())) as server:
        server.serve_forever()
