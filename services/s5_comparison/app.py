"""Stock Comparison HTTP entry point."""

from flask import request

from common.alpha_vantage import AlphaVantageClient
from common.errors import InputValidationError
from common.stock_app import serve_stock, stock_app
from .service import fetch_stock_comparison


def create_app(*, stock_client=None):
    client = stock_client if stock_client is not None else AlphaVantageClient()

    def calculate(data):
        symbols = data.get("symbols")
        if request.method == "POST":
            if not isinstance(symbols, list):
                raise InputValidationError("symbols must be a JSON array of 2–5 stock symbols.", "symbols")
            if "exchanges" in data and not isinstance(data["exchanges"], dict):
                raise InputValidationError("exchanges must be a JSON object.", "exchanges")
        elif symbols is not None:
            symbols = symbols.split(",")

        return fetch_stock_comparison(symbols, data.get("start_date"), data.get("end_date"),
                                      exchange=data.get("exchange", "NYSE"), exchanges=data.get("exchanges"),
                                      client=client)

    return stock_app(__name__, service_id="S5", name="Stock Comparison",
                     description="Ranks 2–5 stocks by percentage price change over common dates.",
                     port=5005, endpoint="/api/v1/comparison", aliases=("/comparison",),
                     fields={"symbols", "start_date", "end_date", "exchange"},
                     post_only={"exchanges"}, exchange_input=True, calculate=calculate)


if __name__ == "__main__":
    serve_stock(create_app())
