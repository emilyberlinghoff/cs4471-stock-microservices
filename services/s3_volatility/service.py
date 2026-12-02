"""Sample volatility of consecutive daily returns, annualized over 252 sessions."""

import math
from decimal import Decimal, DecimalException

from common.errors import ServiceError


def volatility(service, data):
    symbol, start, end, dates, prices = service.load_closes(
        data.get("symbol", data.get("ticker")), data.get("start_date"), data.get("end_date"), minimum_sessions=3
    )
    if any(day not in prices for day in dates):
        raise ServiceError("INCOMPLETE_DATA", f"Missing trading-day prices for {symbol}.", 422)
    try:
        returns = [prices[current] / prices[previous] - 1 for previous, current in zip(dates, dates[1:])]
        mean = sum(returns) / len(returns)
        daily = (sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)).sqrt()
        annual = daily * Decimal(252).sqrt()
        percentages = [float(round(value * 100, 4)) for value in (daily, annual)]
        if not all(math.isfinite(value) for value in percentages):
            raise OverflowError
    except (DecimalException, OverflowError):
        raise ServiceError("INVALID_PRICE", f"Volatility exceeds the numeric range for {symbol}.", 422) from None
    return {"service_id": "S3", "symbol": symbol, "ticker": symbol, "data_points": len(dates),
            "requested_start_date": start.isoformat(), "requested_end_date": end.isoformat(),
            "effective_start_date": dates[0].isoformat(), "effective_end_date": dates[-1].isoformat(),
            "number_of_returns": len(returns), "price_basis": "raw_close",
            "daily_volatility_percent": percentages[0], "annualized_volatility_percent": percentages[1],
            "daily_volatility": float(daily), "annualized_volatility": float(annual)}
