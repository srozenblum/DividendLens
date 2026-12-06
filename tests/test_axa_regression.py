"""AXA (CS.PA) stays in search and in the watchlist when the data is incomplete.

Run: python tests/test_axa_regression.py

Yahoo's quote for this insurer has no EPS line. Net income is on the income
statement and the share count is on the balance sheet. Dividends are annual,
with a real cut in 2020, a euro price, and gaps in the monthly prices.
Search must still return CS.PA when another listing is also named AXA.
"""
import asyncio
import datetime
import json
import math
import subprocess
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
import yahoo_cache

ROOT = Path(__file__).resolve().parents[1]


def test_search_keeps_the_paris_listing_when_a_us_listing_shares_the_name():
    quotes = [
        {
            "symbol": "AXAHY",
            "shortname": "AXA",
            "longname": "AXA SA",
            "exchange": "NYQ",
            "score": 100.0,
            "sector": "Financial Services",
            "industry": "Insurance\u2014Diversified",
        },
        {
            "symbol": "AXTA",
            "shortname": "Axalta Coating Systems Ltd.",
            "exchange": "NYQ",
            "sector": "Basic Materials",
            "industry": "Specialty Chemicals",
        },
        {
            "symbol": "CS.PA",
            "shortname": "AXA",
            "longname": "AXA SA",
            "exchange": "PAR",
            "score": 500.0,
            "sector": "Financial Services",
            "industry": "Insurance\u2014Diversified",
        },
        {
            "symbol": "CS.PA",
            "shortname": "AXA",
            "exchange": "PAR",
        },
    ]
    rows = main.rank_search_quotes(quotes, "AXA")
    symbols = [row["symbol"] for row in rows]
    assert symbols[0] == "CS.PA"
    assert "CS.PA" in symbols
    assert "AXAHY" in symbols
    assert symbols.count("CS.PA") == 1
    # A name that only starts with the query does not jump ahead of AXA itself.
    assert symbols.index("CS.PA") < symbols.index("AXTA")
    typed = main.rank_search_quotes(quotes, "cs.pa")
    assert typed[0]["symbol"] == "CS.PA"


def test_eps_uses_balance_sheet_shares_when_the_eps_line_is_missing():
    income = pd.DataFrame(
        [[100.0, 80.0, 120.0, 90.0]],
        index=["Net Income"],
        columns=pd.to_datetime(["2024-12-31", "2023-12-31", "2022-12-31", "2021-12-31"]),
    )
    shares = pd.DataFrame(
        [[20.0, 20.0, 20.0, 20.0]],
        index=["Ordinary Shares Number"],
        columns=pd.to_datetime(["2024-12-31", "2023-12-31", "2022-12-31", "2021-12-31"]),
    )
    points = main.annual_eps_points(income, shares)
    assert len(points) == 4
    assert {point["eps"] for point in points} == {5.0, 4.0, 6.0, 4.5}
    empty = main.annual_eps_points(income, None)
    assert empty == []


def test_odd_series_still_scores_and_json_has_no_nan():
    prices = []
    year = 2021
    while year <= 2025:
        for month in (1, 3, 6, 9, 12):
            prices.append({"date": f"{year}-{month:02d}-28", "close": 40.0})
        year += 1
    prices.append({"date": "2024-06-28", "close": float("nan")})
    dividends = []
    for year, amount in (
        (2018, 1.26), (2019, 1.34), (2020, 0.73), (2021, 1.43),
        (2022, 1.54), (2023, 1.70), (2024, 1.90), (2025, 2.00),
    ):
        dividends.append({"date": f"{year}-05-15", "amount": amount})
    samples = main.historical_yield_samples(prices, dividends, "2026-12-06", years=5)
    assert samples
    assert all(math.isfinite(sample["yield"]) for sample in samples)
    history = main.dividend_history_metrics(
        {item["date"]: item["amount"] for item in dividends},
        as_of="2026-12-06",
    )
    assert 2020 in history["dividendCutYears"]
    assert history["dividendCutRecent"] is False

    recent = main.score_metrics(
        sector="Financial Services",
        industry="Insurance - Diversified",
        per=12.4,
        dividend_yield=5.0,
        yield_samples=samples,
        pe_points=[{"date": f"{year}-12-31", "pe": 14.0} for year in (2022, 2023, 2024, 2025)],
        eps_status="ok",
        dividend_cut_years=history["dividendCutYears"],
        years_raised=history["yearsDividendRaised"],
        as_of="2026-12-06",
    )
    assert recent["overallRecommendation"] != "fails_filter"
    assert recent["peYearsUsed"] >= 3

    inside = main.score_metrics(
        sector="Financial Services",
        industry="Insurance - Diversified",
        per=12.4,
        dividend_yield=5.0,
        yield_average=4.0,
        pe_average=14.0,
        pe_years_used=4,
        eps_status="ok",
        dividend_cut_years=2020,
        years_raised=0,
        as_of="2024-06-15",
        cut_lookback_years=5,
    )
    assert inside["overallRecommendation"] == "fails_filter"
    assert inside["reason"] == "Cut its dividend in 2020"
    line = main._json_line({"value": float("nan"), "score": inside})
    json.loads(line)
    assert "NaN" not in line and "Infinity" not in line


def test_watchlist_row_survives_an_axa_shaped_payload():
    income = pd.DataFrame(
        [[9623.0, 8000.0, 7000.0, 6500.0, 6000.0]],
        index=["Net Income Common Stockholders"],
        columns=pd.to_datetime(["2025-12-31", "2024-12-31", "2023-12-31", "2022-12-31", "2021-12-31"]),
    )
    shares = pd.DataFrame(
        [[2000.0, 2000.0, 2000.0, 2000.0, 2000.0]],
        index=["Ordinary Shares Number"],
        columns=pd.to_datetime(["2025-12-31", "2024-12-31", "2023-12-31", "2022-12-31", "2021-12-31"]),
    )
    index = []
    values = []
    for year, amount in (
        (2018, 1.26), (2019, 1.34), (2020, 0.73), (2021, 1.43),
        (2022, 1.54), (2023, 1.70), (2024, 1.90), (2025, 2.00),
    ):
        index.append(pd.Timestamp(datetime.date(year, 5, 15)))
        values.append(amount)
    dividends = pd.Series(values, index=index)

    class Fake:
        def __init__(self, symbol):
            self.symbol = symbol

        @property
        def info(self):
            return {
                "quoteType": "EQUITY",
                "longName": "AXA SA",
                "currentPrice": 40.0,
                "currency": "EUR",
                "exchange": "PAR",
                "sector": "Financial Services",
                "industry": "Insurance - Diversified",
                "trailingPE": 12.4,
                "trailingEps": 3.74,
                "dividendRate": 2.0,
                "payoutRatio": 0.6,
                "priceToBook": 1.5,
                "totalDebt": 100.0,
                "ebitda": 50.0,
            }

        @property
        def dividends(self):
            return dividends.copy()

        @property
        def financials(self):
            return income.copy()

        @property
        def balance_sheet(self):
            return shares.copy()

        @property
        def cashflow(self):
            return None

        def history(self, **kwargs):
            dates = pd.to_datetime([
                "2021-01-31", "2021-06-30", "2022-01-31", "2022-12-31",
                "2023-06-30", "2024-05-31", "2024-12-31", "2025-12-31",
            ])
            closes = [40.0, float("nan"), 38.0, 36.0, 42.0, 41.0, 39.0, 40.0]
            return pd.DataFrame({"Close": closes}, index=dates)

    original = main.yf.Ticker
    yahoo_cache.yf.Ticker = Fake
    main.yf.Ticker = Fake
    yahoo_cache.clear_market_cache()
    try:
        row = asyncio.run(main.watchlist_ticker("CS.PA"))
    finally:
        main.yf.Ticker = original
        yahoo_cache.yf.Ticker = original
        yahoo_cache.clear_market_cache()

    assert row["ticker"] == "CS.PA"
    assert row["companyName"] == "AXA SA"
    assert row["metrics"]["peYearsUsed"] >= 3
    assert row["metrics"]["dividendCutRecent"] is False
    assert 2020 in row["scoringInputs"]["dividendCutYears"]
    assert row["scores"]["overallRecommendation"] in {
        "strong_buy", "buy", "neutral", "avoid_overvalued", "fails_filter", "avoid_no_dividends",
    }
    text = json.dumps(row, allow_nan=False)
    assert "CS.PA" in text
    parsed = json.loads(main._json_line({"ok": True, "data": row}))
    assert parsed["data"]["ticker"] == "CS.PA"


def test_saved_watchlist_is_not_cleared_by_settings_or_a_bad_row():
    script = r"""
const fs = require('fs');
const scoring = require('./static/scoring.js');
const app = fs.readFileSync('./static/app.js', 'utf8');

function body(name) {
  const lines = app.split(/\r?\n/);
  const start = lines.findIndex((line) => line.startsWith('function ' + name));
  if (start < 0) throw new Error('missing ' + name);
  const out = [lines[start]];
  for (let i = start + 1; i < lines.length; i++) {
    if (lines[i].startsWith('function ') || lines[i].startsWith('async function ')) break;
    out.push(lines[i]);
  }
  return out.join('\n');
}

const store = { wl: JSON.stringify([
  { symbol: 'CS.PA', name: 'AXA SA', hasScoreInputs: true },
  { symbol: 'SAN.MC', name: 'Santander' },
]) };
const localStorage = {
  getItem: (key) => (key in store ? store[key] : null),
  setItem: (key, value) => { store[key] = String(value); },
};
eval(body('getWatchlist(') + '\n' + body('saveWatchlist('));
const before = store.wl;
saveWatchlist([]);
const kept = store.wl === before;
saveWatchlist([], { allowEmpty: true });
const cleared = JSON.parse(store.wl);
store.wl = '{';
saveWatchlist([]);
const corruptKept = store.wl === '{';
const settings = body('onScoreSettingInput(') + body('writeScoreSettingInputs(') + body('resetScoreSettings(');
const odd = scoring.scoreMetrics({
  sector: 'Financial Services',
  industry: 'Insurance\u2014Diversified',
  per: 12.4,
  dividendYield: 5,
  yieldAverage: 6.5,
  epsStatus: 'ok',
  dividendCutYears: 2020,
  yieldSamples: 'nope',
  asOf: '2024-06-15',
  cutLookbackYears: 5,
});
process.stdout.write(JSON.stringify({
  kept,
  cleared,
  corruptKept,
  settingsTouchList: settings.includes('saveWatchlist'),
  rowGuard: body('renderWatchlistTable(').includes('Could not read this row'),
  oddLabel: odd.overallRecommendation,
  oddReason: odd.reason,
}));
"""
    proc = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    result = json.loads(proc.stdout)
    assert result["kept"] is True
    assert result["cleared"] == []
    assert result["corruptKept"] is True
    assert result["settingsTouchList"] is False
    assert result["rowGuard"] is True
    assert result["oddLabel"] == "fails_filter"
    assert result["oddReason"] == "Cut its dividend in 2020"


if __name__ == "__main__":
    test_search_keeps_the_paris_listing_when_a_us_listing_shares_the_name()
    test_eps_uses_balance_sheet_shares_when_the_eps_line_is_missing()
    test_odd_series_still_scores_and_json_has_no_nan()
    test_watchlist_row_survives_an_axa_shaped_payload()
    test_saved_watchlist_is_not_cleared_by_settings_or_a_bad_row()
    print("All AXA regression tests passed.")
