"""Stock Returns HTTP entry point."""

from common.stock_app import serve_stock, stock_app
from .service import StockReturnsService


def create_app(service=None):
    service = service if service is not None else StockReturnsService()

    def calculate(data):
        return service.run(data.get("symbol"), data.get("start_date"), data.get("end_date"))

    return stock_app(__name__, service_id="S2", name="Stock Returns",
                     description="Daily percentage returns from unadjusted closing prices.",
                     port=5002, endpoint="/api/v1/stock-returns", calculate=calculate)


if __name__ == "__main__":
    serve_stock(create_app())
