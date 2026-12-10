"""A watchlist ticker is fetched again when Yahoo blips.

Run: python tests/test_watchlist_retry.py

The waits are not slept here. The test checks that a ticker which fails
twice is returned on the third try, and that three failures become ok:false
without being stored in the Yahoo cache.
"""
import asyncio
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
import yahoo_cache


def _collect(symbols):
    async def run():
        rows = []
        async for item in main.iter_watchlist_rows(symbols):
            rows.append(item)
        return rows

    return asyncio.run(run())


def _good(symbol):
    return {
        "ticker": str(symbol).upper(),
        "metrics": {"dividendYield": 4.0},
        "scores": {"overallRecommendation": "neutral"},
    }


def test_retry_waits_are_about_one_then_three_seconds():
    random.seed(1)
    first = main._watchlist_retry_delay(0)
    second = main._watchlist_retry_delay(1)
    assert 1.0 <= first <= 1.25
    assert 3.0 <= second <= 3.25


def test_two_failures_then_a_row_is_ok():
    calls = []

    def fetch(symbol, settings=None, fresh=False):
        calls.append(symbol)
        if len(calls) < 3:
            raise RuntimeError("yahoo down")
        return _good(symbol)

    original = main._watchlist_row
    delay = main._watchlist_retry_delay
    main._watchlist_row = fetch
    main._watchlist_retry_delay = lambda attempt: 0
    try:
        rows = _collect(["aaa"])
    finally:
        main._watchlist_row = original
        main._watchlist_retry_delay = delay

    assert calls == ["aaa", "aaa", "aaa"]
    assert len(rows) == 1
    assert rows[0]["ok"] is True
    assert rows[0]["symbol"] == "aaa"
    assert rows[0]["data"]["ticker"] == "AAA"


def test_empty_row_is_retried_then_kept():
    calls = []

    def fetch(symbol, settings=None, fresh=False):
        calls.append(symbol)
        if len(calls) < 3:
            return {}
        return _good(symbol)

    original = main._watchlist_row
    delay = main._watchlist_retry_delay
    main._watchlist_row = fetch
    main._watchlist_retry_delay = lambda attempt: 0
    try:
        rows = _collect(["ccc"])
    finally:
        main._watchlist_row = original
        main._watchlist_retry_delay = delay

    assert len(calls) == 3
    assert rows[0]["ok"] is True
    assert rows[0]["data"]["ticker"] == "CCC"


def test_three_failures_are_not_cached():
    calls = []

    def fetch(symbol, settings=None, fresh=False):
        calls.append(symbol)
        raise RuntimeError("still down")

    original = main._watchlist_row
    delay = main._watchlist_retry_delay
    main._watchlist_row = fetch
    main._watchlist_retry_delay = lambda attempt: 0
    yahoo_cache.clear_market_cache()
    try:
        rows = _collect(["bbb"])
    finally:
        main._watchlist_row = original
        main._watchlist_retry_delay = delay

    assert len(calls) == main.WATCHLIST_FETCH_ATTEMPTS
    assert len(rows) == 1
    assert rows[0]["ok"] is False
    assert rows[0]["symbol"] == "bbb"
    assert "still down" in rows[0]["error"]
    assert len(yahoo_cache.MARKET_CACHE) == 0


if __name__ == "__main__":
    test_retry_waits_are_about_one_then_three_seconds()
    test_two_failures_then_a_row_is_ok()
    test_empty_row_is_retried_then_kept()
    test_three_failures_are_not_cached()
    print("All watchlist retry tests passed.")
