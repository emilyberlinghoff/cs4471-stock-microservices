"""Common HTTP endpoints and lifecycle for independently deployed stock services."""

from pathlib import Path

from flask import Flask, jsonify, render_template

from common.config import application_port, public_url, registry_urls
from common.http import install_errors, read_inputs
from common.registry import Registration
from common.server import serve

ASSETS = Path(__file__).resolve().parent
SINGLE_STOCK_FIELDS = {"symbol", "start_date", "end_date"}


def stock_app(import_name, *, service_id, name, description, port, endpoint, calculate,
              fields=SINGLE_STOCK_FIELDS, aliases=(), post_only=frozenset(), exchange_input=False) -> Flask:
    app = Flask(import_name, template_folder=ASSETS / "templates", static_folder=ASSETS / "static")
    install_errors(app)
    port = application_port(port)
    base = public_url("SERVICE_PUBLIC_URL", port)
    directory = public_url("CONSUMER_PUBLIC_URL", 8080)
    metadata = {
        "service_id": service_id, "name": name, "description": description,
        "url": base + "/", "api_url": base + endpoint,
    }
    app.extensions["stock_service"] = {"port": port, "metadata": metadata}

    @app.get("/")
    def page():
        return render_template("stock.html", service=metadata, directory_url=directory,
                               endpoint=endpoint, multiple="symbols" in fields, exchange_input=exchange_input,
                               symbol_length=64 if exchange_input else 20)

    @app.get("/health")
    def health():
        return jsonify(status="ok", service_id=service_id)

    @app.get("/service-info")
    def service_info():
        return jsonify(metadata)

    def run_calculation():
        return jsonify(calculate(read_inputs(fields, post_only)))

    for path in (endpoint, *aliases):
        app.add_url_rule(path, "calculate", run_calculation, methods=["GET", "POST"])
    return app


def serve_stock(app: Flask) -> None:
    service = app.extensions["stock_service"]
    serve(app, service["port"], Registration(registry_urls(), service["metadata"]))
