import os
from flask import Flask, jsonify, render_template, request

from shared.api import ServiceError, install_errors
from shared.http import TransportError
from shared.registry import RegistryClient


def create_app(registry=None):
    app = Flask(__name__)
    install_errors(app)
    registry = registry if registry is not None else RegistryClient()

    @app.get("/")
    def index():
        return render_template("consumer.html")

    @app.get("/api/services")
    def services():
        try:
            records, active = registry.discover()
        except TransportError:
            raise ServiceError("REGISTRY_UNAVAILABLE", "Service discovery is unavailable. Try again shortly.", 503) from None
        query = request.args.get("q", "").casefold().strip()
        records = [item for item in records if query in
                   (item["title"] + " " + item["description"]).casefold()]
        response = jsonify({"services": records, "registry": active})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health():
        return jsonify({"status": "UP", "service_id": "consumer"})

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.getenv("PORT", "5080")), debug=False)

