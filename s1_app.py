import os
import signal

from flask import Flask, jsonify, render_template

from s1_history import AlphaVantageClient, history
from shared.api import install_errors, read_inputs
from shared.registry import Registration, RegistryClient


def metadata():
    return {"service_id": "S1", "name": "Stock Price History",
            "description": "Daily closing prices for a stock and date range.",
            "url": os.getenv("SERVICE_PUBLIC_URL", "http://localhost:5011").rstrip("/")}


def create_app(client=None):
    app = Flask(__name__)
    install_errors(app)
    stock_client = client if client is not None else AlphaVantageClient()

    @app.get("/")
    def page():
        return render_template("history.html")

    @app.route("/api/v1/stock-history", methods=["GET", "POST"])
    def prices():
        data = read_inputs({"symbol", "start_date", "end_date"})
        return jsonify(history(data.get("symbol"), data.get("start_date"),
                               data.get("end_date"), stock_client))

    @app.get("/health")
    def health():
        return jsonify({"status": "UP", "service_id": "S1"})

    @app.get("/service-info")
    def info():
        return jsonify(metadata())

    return app


if __name__ == "__main__":
    from werkzeug.serving import make_server
    registration = Registration(RegistryClient(), metadata())
    server = make_server("0.0.0.0", int(os.getenv("PORT", "5011")), create_app(), threaded=True)

    def stop(signum, frame):
        raise KeyboardInterrupt()

    signal.signal(signal.SIGTERM, stop)
    registration.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        registration.stop()

