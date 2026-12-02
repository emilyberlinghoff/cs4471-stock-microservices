import logging
import os
import threading
import time
from urllib.parse import urlparse

from shared.http import request_json, TransportError


def registry_urls():
    return [url.strip().rstrip("/") for url in os.getenv(
        "REGISTRY_URLS", "http://localhost:5000,http://localhost:5002").split(",") if url.strip()]


def normalize_services(payload):
    if isinstance(payload, dict):
        payload = payload.get("services", payload)
        if isinstance(payload, dict):
            payload = list(payload.values())
    if not isinstance(payload, list):
        raise TransportError()
    services = []
    for item in payload:
        if not isinstance(item, dict):
            raise TransportError()
        url = item.get("url", "")
        if not isinstance(url, str):
            continue
        try:
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
                continue
            parsed.port  # Reject invalid ports before returning links to the browser.
        except ValueError:
            continue
        title = item.get("name", item.get("title", ""))
        if not isinstance(title, str) or not title:
            continue
        services.append({"id": item.get("service_id", item.get("id", "")), "title": title,
                         "description": str(item.get("description", "")), "url": url})
    return services


class RegistryClient:
    def __init__(self, urls=None, transport=request_json):
        self.urls = registry_urls() if urls is None else urls
        self.transport = transport

    def discover(self):
        path = os.getenv("REGISTRY_DISCOVERY_PATH", "/services")
        for url in self.urls:
            try:
                services = normalize_services(self.transport(url + path, timeout=2))
                return services, url
            except TransportError:
                continue
        raise TransportError(503)

    def publish(self, url, path, payload):
        self.transport(url + path, method="POST", payload=payload, timeout=2)


class Registration:
    def __init__(self, client, metadata):
        self.client, self.metadata = client, metadata
        self.stopped = threading.Event()
        self.threads = []

    def renew(self, url):
        identity = {"service_id": self.metadata["service_id"]}
        registered = False
        while not self.stopped.is_set():
            started = time.monotonic()
            try:
                if registered:
                    self.client.publish(url, "/heartbeat", identity)
                else:
                    self.client.publish(url, "/register", self.metadata)
                registered = True
            except TransportError:
                registered = False
            self.stopped.wait(max(0, 3 - (time.monotonic() - started)))
        try:
            self.client.publish(url, os.getenv("REGISTRY_DEREGISTER_PATH", "/deregister"), identity)
        except TransportError:
            logging.info("Registry did not acknowledge removal of %s", identity["service_id"])

    def start(self):
        for url in self.client.urls:
            thread = threading.Thread(target=self.renew, args=(url,), daemon=True)
            self.threads.append(thread)
            thread.start()

    def stop(self):
        self.stopped.set()
        for thread in self.threads:
            thread.join()

