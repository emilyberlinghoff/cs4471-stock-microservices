"""Script Alpha Vantage transport responses without sockets or real delays."""

import json
from collections import deque

from common.alpha_vantage import SERIES_KEY


class Reply:
    def __init__(self, payload=None, status=200, *, body=None):
        self.body = json.dumps(payload).encode() if body is None else body
        self.status_code = status
        self.closed = False

    def iter_content(self, chunk_size):
        yield self.body

    def close(self):
        self.closed = True


class ScriptedTransport:
    def __init__(self, *steps):
        self.steps = deque(steps)
        self.calls = []

    def get(self, url, **options):
        self.calls.append((url, options))
        step = self.steps.popleft()
        if isinstance(step, Exception):
            raise step
        return step


def provider_payload(symbol, prices):
    return {"Meta Data": {"2. Symbol": symbol}, SERIES_KEY: {day: {"4. close": price} for day, price in prices.items()}}
