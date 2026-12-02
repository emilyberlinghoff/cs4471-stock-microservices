"""Stock Price History HTTP entry point."""

from common.alpha_vantage import AlphaVantageClient
from common.stock_app import serve_stock, stock_app
from .service import history


def create_app(client=None):
    client = client if client is not None else AlphaVantageClient()

    def calculate(data):
        return history(data.get("symbol"), data.get("start_date"), data.get("end_date"), client)

    return stock_app(__name__, service_id="S1", name="Stock Price History",
                     description="Daily unadjusted closing prices for a stock and date range.",
                     port=5001, endpoint="/api/v1/stock-history", calculate=calculate)


if __name__ == "__main__":
    serve_stock(create_app())
