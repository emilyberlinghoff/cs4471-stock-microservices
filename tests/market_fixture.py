"""Deterministic Alpha Vantage-compatible data for integration tests."""

import json
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs, urlsplit

import exchange_calendars


def histories_for_test():
    dates = exchange_calendars.get_calendar("XNYS").sessions_in_range("2024-09-01", "2025-12-31")
    return {
        symbol: {str(day.date()): {"4. close": str(100 + index * slope)} for index, day in enumerate(dates)}
        for symbol, slope in [("IBM", 1), ("MSFT", 2), ("AAPL", 3), ("AMD", 4), ("ORCL", 5)]
    }


def reference_return_percent(prior, current):
    """Round a nonnegative fixture return using integer arithmetic, ties up."""
    scaled, remainder = divmod((current - prior) * 1_000_000, prior)
    return (scaled + (2 * remainder >= prior)) / 10_000


def provider_handler(histories):
    class Provider(BaseHTTPRequestHandler):
        limited = False
        mode = "success"
        attempts = Counter()
        starts = []
        lock = Lock()

        def do_GET(self):
            query = parse_qs(urlsplit(self.path).query)
            symbol = query.get("symbol", [""])[0]
            with self.lock:
                mode = self.mode
                self.attempts[symbol] += 1
                attempt = self.attempts[symbol]
                self.starts.append((symbol, time.monotonic()))
            if symbol == "STALL" or mode == "unresponsive":
                # A quiet socket exercises the network-inactivity and overall lookup bounds.
                time.sleep(20)
                return
            if mode == "delayed":
                time.sleep(3.2)
            status = 200
            if self.limited:
                payload = {"Note": "Rate limit reached"}
            elif mode == "error" or (mode == "retry" and attempt == 1):
                status, payload = 503, {}
            elif symbol in histories:
                history = histories[symbol]
                if query.get("outputsize") == ["compact"]:
                    history = {day: history[day] for day in sorted(history)[-100:]}
                payload = {"Meta Data": {"2. Symbol": symbol}, "Time Series (Daily)": history}
            else:
                payload = {"Error Message": "Invalid API call. Please retry."}
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    return Provider


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 8090), provider_handler(histories_for_test())) as server:
        server.serve_forever()
