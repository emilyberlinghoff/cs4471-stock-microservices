"""Port and URL conventions for direct execution and Compose."""

import os
from urllib.parse import urlsplit

DEFAULT_REGISTRIES = "http://localhost:5000,http://localhost:5006"


def http_url(value: str) -> str:
    value = value.rstrip("/")
    address = urlsplit(value)
    if (address.scheme not in ("http", "https") or not address.hostname
            or address.username is not None or address.password is not None
            or any(ord(char) < 33 or char.isspace() or char == "\\" for char in value)
            or address.query or address.fragment or address.port == 0):
        raise ValueError("Expected an absolute HTTP(S) URL without credentials, query or fragment.")
    return value


def registry_urls() -> tuple[str, ...]:
    return tuple(dict.fromkeys(http_url(value.strip()) for value in
                               os.getenv("REGISTRY_URLS", DEFAULT_REGISTRIES).split(",")
                               if value.strip()))


def application_port(default: int) -> int:
    return int(os.getenv("PORT", default))


def public_url(variable: str, port: int) -> str:
    return http_url(os.getenv(variable) or f"http://localhost:{port}")
