"""Run the QR1 in-memory calculation and JSON serialization workloads."""

import json
import statistics
import time
from datetime import date
from decimal import Decimal
from functools import partial
from types import SimpleNamespace

from services.s1_history.service import history
from services.s2_returns.service import calculate_returns_from_prices
from services.s3_volatility.service import volatility
from services.s4_moving_averages.calculation import calculate_moving_averages
from services.s5_comparison.calculation import compare_stocks
from tests.market_fixture import histories_for_test, reference_return_percent
from tests.metrics import environment, report


def workloads():
    provider_histories = histories_for_test()
    days = list(provider_histories["IBM"])[:300]
    assert len(days) == 300
    start, end = days[0], days[-1]
    histories = {symbol: {day: series[day] for day in days} for symbol, series in provider_histories.items()}
    closes = {symbol: {day: row["4. close"] for day, row in series.items()} for symbol, series in histories.items()}
    decimals = {date.fromisoformat(day): Decimal(value) for day, value in closes["IBM"].items()}
    sessions = list(decimals)
    provider = SimpleNamespace(fetch_daily_series=histories.__getitem__, outputsize="full")
    completed = SimpleNamespace(load_closes=lambda *args, **kwargs: ("IBM", sessions[0], sessions[-1], sessions, decimals))
    result_dates = {"requested_start_date": start, "requested_end_date": end,
                    "effective_start_date": start, "effective_end_date": end}
    changes = [100 / (100 + i) for i in range(299)]
    daily_percent = statistics.stdev(changes)

    yield "S1", 1, partial(history, "IBM", start, end, provider), {
        "service_id": "S1", "symbol": "IBM", **result_dates, "price_basis": "daily_close_unadjusted",
        "price_currency": "source_currency",
        "observations": [{"date": day, "close": 100 + i} for i, day in enumerate(days)],
    }
    yield "S2", 1, partial(calculate_returns_from_prices, decimals, sessions, "IBM", sessions[0], sessions[-1]), {
        "service_id": "S2", "symbol": "IBM", **result_dates, "price_basis": "raw_close",
        "number_of_returns": 299,
        "returns": [{"date": day, "return_percent": reference_return_percent(i + 100, i + 101)}
                    for i, day in enumerate(days[1:])],
    }
    inputs = {"symbol": "IBM", "start_date": start, "end_date": end}
    yield "S3", 1, partial(volatility, completed, inputs), {
        "service_id": "S3", "symbol": "IBM", "ticker": "IBM", **result_dates,
        "data_points": 300, "number_of_returns": 299, "price_basis": "raw_close",
        "daily_volatility_percent": round(daily_percent, 4),
        "annualized_volatility_percent": round(daily_percent * 252 ** 0.5, 4),
    }
    yield "S4", 1, partial(calculate_moving_averages, "IBM", days[49], end, closes["IBM"], trading_dates=days), {
        "service_id": "S4", "symbol": "IBM", "start_date": days[49], "end_date": end,
        "price_basis": "unadjusted_daily_close",
        "moving_averages": [{"date": day, "sma_20": 100 + i - 9.5, "sma_50": 100 + i - 24.5,
                             "sma_20_reason": None, "sma_50_reason": None} for i, day in enumerate(days) if i >= 49],
    }
    for count in range(2, 6):
        symbols = list(closes)[:count]
        yield "S5", count, partial(compare_stocks, symbols, start, end, closes,
                                   trading_dates=dict.fromkeys(symbols, days)), {
            "service_id": "S5", "start_date": start, "end_date": end, "effective_start_date": start,
            "effective_end_date": end, "price_basis": "unadjusted_daily_close",
            "ranking": [{"symbol": symbols[i], "percentage_change": 299 * (i + 1)} for i in reversed(range(count))],
        }


def main():
    print(json.dumps(environment()))
    for service, count, calculate, expected in workloads():
        samples = []
        wall = time.perf_counter()
        for _ in range(100):
            started = time.perf_counter()
            encoded = json.dumps(calculate(), allow_nan=False)
            elapsed = time.perf_counter() - started
            result = json.loads(encoded)
            correct = all(result.get(key) == value for key, value in expected.items())
            samples.append((elapsed, correct))
        metrics = report("QR1", samples, time.perf_counter() - wall, deadline=1, service=service,
                         symbols=count, prices_per_symbol=300, concurrency=1, provider="in-memory")
        assert metrics["failed"] == 0, f"{service} produced incorrect output"
        assert metrics["within_deadline"] >= 95, f"{service} missed the QR1 timing target"


if __name__ == "__main__":
    main()
