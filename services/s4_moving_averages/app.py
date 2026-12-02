"""Moving Averages HTTP entry point."""

from common.alpha_vantage import AlphaVantageClient
from common.stock_app import SINGLE_STOCK_FIELDS, serve_stock, stock_app
from .service import fetch_moving_averages


def create_app(*, stock_client=None):
    client = stock_client if stock_client is not None else AlphaVantageClient()

    def calculate(data):
        return fetch_moving_averages(data.get("symbol"), data.get("start_date"), data.get("end_date"),
                                     exchange=data.get("exchange", "NYSE"), client=client)

    return stock_app(__name__, service_id="S4", name="Moving Averages",
                     description="20- and 50-trading-day simple moving averages.",
                     port=5004, endpoint="/api/v1/moving-averages", aliases=("/moving-averages",),
                     fields=SINGLE_STOCK_FIELDS | {"exchange"}, exchange_input=True, calculate=calculate)


if __name__ == "__main__":
    serve_stock(create_app())
