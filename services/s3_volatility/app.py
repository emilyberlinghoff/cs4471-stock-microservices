"""Stock Volatility HTTP entry point."""

from common.completed_closes import CompletedCloses
from common.stock_app import SINGLE_STOCK_FIELDS, serve_stock, stock_app
from .service import volatility


def create_app(service=None):
    service = service if service is not None else CompletedCloses()

    def calculate(data):
        return volatility(service, data)

    app = stock_app(__name__, service_id="S3", name="Stock Volatility",
                    description="Daily and annualized volatility for a stock and date range.",
                    port=5003, endpoint="/api/v1/volatility", aliases=("/volatility",),
                    fields=SINGLE_STOCK_FIELDS | {"ticker"}, calculate=calculate)

    @app.after_request
    def cors(response):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        return response

    return app


if __name__ == "__main__":
    serve_stock(create_app())
