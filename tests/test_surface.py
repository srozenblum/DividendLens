"""Pins the public surface so a cleanup cannot silently move it.

Run: python tests/test_surface.py

Routes, stored keys, and one scored example stay as they are today.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main

ROOT = Path(__file__).resolve().parents[1]

API_ROUTES = {
    "/api/analyze/{ticker}",
    "/api/dividends-received",
    "/api/fx",
    "/api/historical-price",
    "/api/historical-yield",
    "/api/search",
    "/api/watchlist",
    "/api/watchlist/{ticker}",
}

STORAGE_KEYS = (
    "dlBaseCurrency",
    "dlCurrency",
    "dlHoldings",
    "dlHoldingsNotice",
    "dlMinYield",
    "dlRecHistory",
    "dlTheme",
    "dlWithholdingTax",
    "dlYieldFloor",
    "portfolio",
    "wl",
    "wl_updated",
)


def test_api_routes_stay():
    paths = {getattr(route, "path", None) for route in main.app.routes}
    assert API_ROUTES <= paths


def test_browser_storage_keys_stay():
    text = "\n".join(
        (ROOT / "static" / name).read_text()
        for name in ("app.js", "portfolio.js", "withholding.js", "index.html")
    )
    for key in STORAGE_KEYS:
        assert key in text


def test_score_stock_example_stays():
    info = {
        "sector": "Communication Services",
        "industry": "Telecom Services",
        "trailingPE": 13.0,
        "trailingEps": 3.0,
        "dividendRate": 4.8,
        "currentPrice": 100.0,
        "payoutRatio": 0.55,
        "priceToBook": 1.4,
        "currency": "USD",
        "financialCurrency": "USD",
    }
    scores = main.score_stock(
        info,
        2.0,
        settings={"yieldFloor": 4, "growerFloor": 3, "bandPercent": 10, "averageYears": 5, "cutLookbackYears": 5},
        yield_average=3.9,
        pe_average=17.0,
        pe_years_used=4,
        years_raised=5,
        as_of="2026-01-15",
    )
    assert scores["overallRecommendation"] == "strong_buy"
    assert scores["epsStatus"] == "ok"
    assert scores["peState"] == "better"
    assert scores["yieldState"] == "better"
    assert scores["reason"] == "Yield above its median and P/E below it"
    assert scores["dividendCutYear"] is None


if __name__ == "__main__":
    test_api_routes_stay()
    test_browser_storage_keys_stay()
    test_score_stock_example_stays()
    print("All surface tests passed.")
