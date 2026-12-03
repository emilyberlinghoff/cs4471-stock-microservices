"""In-memory service registry with expiring leases."""

import threading
import time

from flask import Flask, jsonify, request

from common.config import application_port, http_url
from common.errors import InputValidationError
from common.http import install_errors
from common.registry import LEASE_SECONDS, RECOVERY_SECONDS
from common.server import serve


def create_app(*, clock=time.monotonic):
    app = Flask(__name__)
    install_errors(app)
    services = {}
    lock = threading.Lock()
    ready_at = clock() + RECOVERY_SECONDS

    def prune(now):
        for key, record in list(services.items()):
            if now - record["renewed_at"] >= LEASE_SECONDS:
                del services[key]
                app.logger.info("Expired lease for %s", key)

    def read_identity():
        data = request.get_json(silent=True)
        service_id = data.get("service_id") if isinstance(data, dict) else None
        if not isinstance(service_id, str) or not service_id.strip():
            raise InputValidationError("Provide a non-empty service ID.", "service_id")
        return data, service_id

    @app.get("/")
    @app.get("/health")
    def health():
        with lock:
            now = clock()
            prune(now)
            return jsonify(status="ok", service="Service Registry", active_nodes=len(services),
                           discovery_ready=now >= ready_at)

    @app.post("/register")
    def register():
        data, service_id = read_identity()
        name = data.get("name", "")
        description = data.get("description", "")
        for field, value in (("name", name), ("description", description)):
            if not isinstance(value, str):
                raise InputValidationError("Provide a service name and description as strings.", field)
        metadata = {"service_id": service_id, "name": name or service_id, "description": description}
        for field in ("url", "api_url"):
            if field == "api_url" and field not in data:
                continue
            value = data.get(field)
            try:
                if not isinstance(value, str):
                    raise ValueError
                http_url(value)
            except ValueError:
                raise InputValidationError("Provide an absolute HTTP(S) URL.", field) from None
            metadata[field] = value
        with lock:
            services[service_id] = {"metadata": metadata, "renewed_at": clock(), "last_seen": time.time()}
        app.logger.info("Registered %s", service_id)
        return jsonify(message=f"Service {service_id} successfully registered / renewed")

    @app.post("/heartbeat")
    def heartbeat():
        _, service_id = read_identity()
        with lock:
            now = clock()
            prune(now)
            service = services.get(service_id)
            if service is not None:
                service["renewed_at"] = now
                service["last_seen"] = time.time()
                return jsonify(status="heartbeat acknowledged")
        return jsonify(error={"code": "NOT_REGISTERED", "message": "Register the service first."}), 404

    @app.get("/services")
    def list_services():
        query = request.args.get("q", "").strip().casefold()
        with lock:
            now = clock()
            if now < ready_at:
                return jsonify(error={"code": "REGISTRY_RECOVERING",
                                      "message": "Waiting for services to renew leases."}), 503
            prune(now)
            snapshot = {
                key: {**record["metadata"], "last_seen": record["last_seen"]}
                for key, record in services.items()
                if any(query in record["metadata"][field].casefold() for field in ("service_id", "name", "description"))
            }
        return jsonify(snapshot)

    return app


if __name__ == "__main__":
    serve(create_app(), application_port(5000))
