"""Search the registries and redirect users to the selected stock service."""

from pathlib import Path

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for
from jinja2 import ChoiceLoader, FileSystemLoader

from common.config import application_port, http_url, registry_urls
from common.registry import discover
from common.server import serve

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT.parent / "common"


def create_app() -> Flask:
    app = Flask(__name__, template_folder=".", static_folder=ASSETS / "static")
    app.jinja_loader = ChoiceLoader([app.jinja_loader, FileSystemLoader(ASSETS / "templates")])
    urls = registry_urls()

    @app.get("/")
    @app.get("/consumer")
    def search():
        query = request.args.get("q", "").strip()
        services, registry = discover(urls, query)
        return render_template("index.html", services=services, registry=registry, query=query), 200 if registry else 503

    @app.get("/health")
    def health():
        return jsonify(status="ok", service="Stock Service Directory")

    @app.get("/api/services")
    def api_services():
        services, registry = discover(urls, request.args.get("q", ""))
        if not registry:
            return jsonify(error={"code": "REGISTRY_UNAVAILABLE", "message": "Both registries are unavailable."}), 503
        return jsonify(registry=registry, services=[
            dict(item, title=item["name"], page=url_for("service_page", service_id=item["service_id"]))
            for item in services
        ])

    @app.get("/services/<service_id>")
    def service_page(service_id):
        services, registry = discover(urls, service_id)
        if not registry:
            return render_template("index.html", services=[], registry=None, query=""), 503
        service = next((item for item in services if item["service_id"] == service_id), None)
        if service is None:
            abort(404, "This service is no longer registered.")
        try:
            http_url(service["url"])
        except (KeyError, ValueError, TypeError, AttributeError):
            abort(502, "The service has an invalid address.")
        return redirect(service["url"])

    return app


if __name__ == "__main__":
    serve(create_app(), application_port(8080))
