"""Daily percentage returns from consecutive unadjusted closes."""

from decimal import Decimal, DecimalException, ROUND_HALF_UP

from common.completed_closes import CompletedCloses
from common.errors import ServiceError


def calculate_returns_from_prices(prices, trading_dates, symbol, start_date, end_date):
    """Calculate percentage returns between consecutive trading days."""
    pairs = list(zip(trading_dates, trading_dates[1:]))
    if not any(day1 in prices and day2 in prices for day1, day2 in pairs):
        raise ServiceError("INSUFFICIENT_DATA", f"Not enough consecutive prices for {symbol}.", 422)

    missing = [day.isoformat() for day in trading_dates if day not in prices]
    if missing:
        raise ServiceError("INCOMPLETE_DATA", f"Missing trading-day prices for {symbol}: {', '.join(missing[:5])}.", 422)

    returns = []
    for previous_day, current_day in pairs:
        try:
            # Convert to a percentage, then round to 4 decimal places.
            percentage = (prices[current_day] / prices[previous_day] - 1) * 100
            percentage = percentage.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        except DecimalException:
            raise ServiceError("INVALID_PRICE", f"Could not calculate a valid return for {symbol}.", 422)

        returns.append({
            "date": current_day.isoformat(),
            "return_percent": float(percentage),
        })

    return {
        "service_id": "S2",
        "symbol": symbol,
        "requested_start_date": start_date.isoformat(),
        "requested_end_date": end_date.isoformat(),
        "effective_start_date": trading_dates[0].isoformat(),
        "effective_end_date": trading_dates[-1].isoformat(),
        "price_basis": "raw_close",
        "number_of_returns": len(returns),
        "returns": returns,
    }


class StockReturnsService:
    def __init__(self, client=None, calendar_name=None, now=None, availability_lag_minutes=None):
        self.closes = CompletedCloses(client, calendar_name, now, availability_lag_minutes)
        self.client = self.closes.client

    def run(self, symbol, start_date, end_date):
        symbol, start, end, trading_dates, prices = self.closes.load_closes(symbol, start_date, end_date)
        return calculate_returns_from_prices(prices, trading_dates, symbol, start, end)
