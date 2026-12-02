"""Independent lease renewal and ordered registry discovery over HTTP."""

import logging
import threading
from urllib.parse import urlsplit

import requests

LEASE_SECONDS = 10
HEARTBEAT_SECONDS = 3
REGISTRY_TIMEOUT = 2
RECOVERY_SECONDS = HEARTBEAT_SECONDS + REGISTRY_TIMEOUT
LOGGER = logging.getLogger(__name__)


class Registration:
    def __init__(self, urls: tuple[str, ...], metadata: dict):
        self.urls = urls
        self.metadata = metadata
        self.stopped = threading.Event()
        self.threads = []

    def _post(self, session, url: str, path: str, payload: dict) -> int | None:
        try:
            with session.post(url + path, json=payload, timeout=REGISTRY_TIMEOUT,
                              allow_redirects=False) as response:
                return response.status_code
        except requests.RequestException:
            return None

    def _renew(self, url: str) -> None:
        identity = {"service_id": self.metadata["service_id"]}
        registered = False
        with requests.Session() as session:
            while not self.stopped.is_set():
                previously_registered = registered
                status = self._post(session, url, "/heartbeat", identity) if registered else 404
                if status == 404 and not self.stopped.is_set():
                    status = self._post(session, url, "/register", self.metadata)
                registered = status == 200
                if registered and not previously_registered:
                    LOGGER.info("Registered %s with %s", identity["service_id"], urlsplit(url).hostname)
                elif previously_registered and not registered:
                    LOGGER.warning("Lost %s lease at %s", identity["service_id"], urlsplit(url).hostname)
                self.stopped.wait(HEARTBEAT_SECONDS)

    def start(self) -> None:
        for url in self.urls:
            thread = threading.Thread(target=self._renew, args=(url,), daemon=True, name="registry-lease")
            thread.start()
            self.threads.append(thread)

    def stop(self) -> None:
        self.stopped.set()
        for thread in self.threads:
            thread.join(timeout=REGISTRY_TIMEOUT + 0.5)


def discover(urls: tuple[str, ...], query: str) -> tuple[list[dict], str | None]:
    for index, base in enumerate(urls):
        try:
            with requests.get(base + "/services", params={"q": query}, timeout=REGISTRY_TIMEOUT,
                              allow_redirects=False) as response:
                if response.status_code != 200:
                    continue
                records = response.json()
            if not isinstance(records, dict):
                continue
            services = sorted(records.values(), key=lambda item: item["name"].casefold())
            return services, "Primary" if index == 0 else "Backup"
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            continue
    return [], None
