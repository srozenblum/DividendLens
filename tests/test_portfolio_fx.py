"""AUD rates from one Yahoo download, reused from the short FX cache.

Run: python tests/test_portfolio_fx.py
"""
import asyncio
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
import yahoo_cache


class Download:
    def __init__(self, frames):
        self.frames = list(frames)
        self.calls = []

    def __call__(self, symbols, **kwargs):
        self.calls.append(list(symbols))
        if not self.frames:
            raise AssertionError("unexpected FX download")
        frame = self.frames.pop(0)
        if isinstance(frame, Exception):
            raise frame
        return frame


def _frame(prices):
    """prices: {symbol: [closes]}. A trailing None is an empty session."""
    columns = pd.MultiIndex.from_product([["Close"], list(prices)])
    rows = list(zip(*(prices[symbol] for symbol in prices)))
    return pd.DataFrame(rows, columns=columns)


def test_fx_ttl_is_shorter_than_the_quote_cache():
    assert yahoo_cache.FX_TTL_SECONDS <= 10 * 60
    assert yahoo_cache.FX_TTL_SECONDS < yahoo_cache.INFO_TTL_SECONDS


def test_one_download_serves_every_missing_pair_and_then_the_cache():
    yahoo_cache.clear_market_cache()
    frame = _frame({
        "USDAUD=X": [1.50, 1.55],
        "EURAUD=X": [1.64, None],
        "GBPAUD=X": [1.97, 1.98],
    })
    download = Download([frame, frame])
    original = yahoo_cache.yf.download
    yahoo_cache.yf.download = download
    try:
        first = main.aud_rates_for(["USD", "EUR", "GBp", "AUD", "USD", ""])
        assert download.calls == [["USDAUD=X", "EURAUD=X", "GBPAUD=X"]]
        assert first["quote"] == "AUD"
        assert first["missing"] == []
        assert first["rates"]["USD"] == 1.55
        # The last EUR close is blank, so the previous session is kept.
        assert first["rates"]["EUR"] == 1.64
        assert abs(first["rates"]["GBp"] - 1.98 / 100) < 1e-12
        assert first["rates"]["AUD"] == 1.0

        second = main.aud_rates_for(["USD", "EUR", "GBp"])
        assert download.calls == [["USDAUD=X", "EURAUD=X", "GBPAUD=X"]]
        assert second["rates"]["USD"] == 1.55

        fresh = main.aud_rates_for(["USD"], fresh=True)
        assert len(download.calls) == 2
        assert download.calls[1] == ["USDAUD=X"]
        assert fresh["rates"]["USD"] == 1.55
    finally:
        yahoo_cache.yf.download = original
        yahoo_cache.clear_market_cache()


def test_a_missing_pair_is_listed_and_not_cached():
    yahoo_cache.clear_market_cache()
    frame = _frame({"USDAUD=X": [1.50]})
    download = Download([frame, frame])
    original = yahoo_cache.yf.download
    yahoo_cache.yf.download = download
    try:
        result = main.aud_rates_for(["USD", "CHF"])
        assert result["rates"] == {"USD": 1.50}
        assert result["missing"] == ["CHF"]
        # CHF was not stored, so the next refresh asks for it again.
        again = main.aud_rates_for(["CHF"])
        assert again["rates"] == {}
        assert again["missing"] == ["CHF"]
        assert download.calls == [["USDAUD=X", "CHFAUD=X"], ["CHFAUD=X"]]
    finally:
        yahoo_cache.yf.download = original
        yahoo_cache.clear_market_cache()


def test_a_failed_download_does_not_raise_or_stick():
    yahoo_cache.clear_market_cache()
    download = Download([ValueError("yahoo down"), _frame({"USDAUD=X": [1.40]})])
    original = yahoo_cache.yf.download
    yahoo_cache.yf.download = download
    try:
        failed = main.aud_rates_for(["USD"])
        assert failed["rates"] == {}
        assert failed["missing"] == ["USD"]
        recovered = main.aud_rates_for(["USD"])
        assert recovered["rates"]["USD"] == 1.40
        assert recovered["missing"] == []
    finally:
        yahoo_cache.yf.download = original
        yahoo_cache.clear_market_cache()


def test_another_base_reuses_the_aud_pairs_and_scales_pence():
    yahoo_cache.clear_market_cache()
    frame = _frame({
        "USDAUD=X": [1.50],
        "EURAUD=X": [1.60],
        "GBPAUD=X": [2.00],
    })
    download = Download([frame, frame])
    original = yahoo_cache.yf.download
    yahoo_cache.yf.download = download
    try:
        result = main.rates_for(["USD", "GBp", "EUR", "CHF"], quote="EUR")
        assert result["quote"] == "EUR"
        assert abs(result["rates"]["USD"] - 1.50 / 1.60) < 1e-12
        assert result["rates"]["EUR"] == 1.0
        assert abs(result["rates"]["GBp"] - (2.00 / 100) / 1.60) < 1e-12
        assert result["missing"] == ["CHF"]
        assert download.calls == [["USDAUD=X", "GBPAUD=X", "CHFAUD=X", "EURAUD=X"]]

        pounds = main.rates_for(["GBp"], quote="GBP")
        assert pounds["rates"]["GBp"] == 0.01
        assert pounds["missing"] == []
        assert len(download.calls) == 1

        payload = asyncio.run(main.fx_rates("USD", quote="eur"))
        assert payload["quote"] == "EUR"
        assert abs(payload["rates"]["USD"] - 1.50 / 1.60) < 1e-12
        assert len(download.calls) == 1
    finally:
        yahoo_cache.yf.download = original
        yahoo_cache.clear_market_cache()


def test_fx_endpoint_returns_the_same_payload():
    yahoo_cache.clear_market_cache()
    download = Download([_frame({"EURAUD=X": [1.70]})])
    original = yahoo_cache.yf.download
    yahoo_cache.yf.download = download
    try:
        payload = asyncio.run(main.fx_rates("EUR,AUD"))
        assert payload["quote"] == "AUD"
        assert payload["rates"]["EUR"] == 1.70
        assert payload["rates"]["AUD"] == 1.0
        assert payload["missing"] == []
        assert download.calls == [["EURAUD=X"]]
        empty = asyncio.run(main.fx_rates(""))
        assert empty == {"quote": "AUD", "rates": {}, "missing": []}
        assert download.calls == [["EURAUD=X"]]
    finally:
        yahoo_cache.yf.download = original
        yahoo_cache.clear_market_cache()


if __name__ == "__main__":
    test_fx_ttl_is_shorter_than_the_quote_cache()
    test_one_download_serves_every_missing_pair_and_then_the_cache()
    test_a_missing_pair_is_listed_and_not_cached()
    test_a_failed_download_does_not_raise_or_stick()
    test_another_base_reuses_the_aud_pairs_and_scales_pence()
    test_fx_endpoint_returns_the_same_payload()
    print("All portfolio FX tests passed.")
