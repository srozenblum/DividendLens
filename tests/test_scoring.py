"""Yield and P/E versus each company's own history.

Run: python tests/test_scoring.py

The same cases are scored by score_metrics in main.py and by static/scoring.js.
A mismatch fails the run. The historical averages are checked on a synthetic
series in both languages too.

The previous absolute P/E cap, the sector yield bands, the "too many missing
ratios" label and the Strong Buy downgrade on a cash-flow warning are gone.
Those cases are not in this file anymore.
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main

ROOT = Path(__file__).resolve().parents[1]
AS_OF = "2026-06-15"
SCORE_KEYS = (
    "perScore",
    "yieldScore",
    "debtScore",
    "bookScore",
    "payoutScore",
    "overallRecommendation",
    "reason",
    "yieldLine",
    "peLine",
    "yieldState",
    "peState",
    "sustainabilityWarning",
    "sectorProfile",
    "epsStatus",
    "dividendCutYear",
)

# A cheap payer versus its own history: yield 4.80% against a 3.90% average,
# P/E 13 against a 17 average. Both clear a 10% band.
_BASE = {
    "sector": "Communication Services",
    "industry": "Telecom Services",
    "per": 13.0,
    "dividendYield": 4.80,
    "yieldAverage": 3.90,
    "peAverage": 17.0,
    "peYearsUsed": 4,
    "yearsDividendRaised": 5,
    "epsStatus": "ok",
    "asOf": AS_OF,
    "debtToEbitda": 2.1,
    "priceToBook": 1.4,
    "payoutRatio": 55,
    "yieldFloor": 4,
    "growerFloor": 3,
    "bandPercent": 10,
    "averageYears": 5,
    "cutLookbackYears": 5,
}


def _case(name, expected, **overrides):
    data = dict(_BASE)
    data.update(overrides)
    return {"name": name, "input": data, "expected": expected}


CASES = [
    _case("both better and yield at the floor is strong buy", {
        "overallRecommendation": "strong_buy",
        "yieldState": "better",
        "peState": "better",
        "reason": "Yield above its median and P/E below it",
        "sustainabilityWarning": False,
    }),
    _case("yield exactly on the high band edge is better", {
        "yieldState": "better",
        "overallRecommendation": "strong_buy",
    }, dividendYield=4.29, yieldAverage=3.90),
    _case("yield that displays as the high edge is better", {
        "yieldState": "better",
    }, dividendYield=4.286, yieldAverage=3.90),
    _case("yield just under the displayed high edge is near", {
        "yieldState": "near",
        "overallRecommendation": "buy",
        "reason": "P/E below its median",
    }, dividendYield=4.284, yieldAverage=3.90),
    _case("yield exactly on the low band edge is worse", {
        "yieldState": "worse",
        "peState": "near",
        "overallRecommendation": "avoid_overvalued",
        "reason": "Yield below its median",
    }, dividendYield=9.00, yieldAverage=10.0, per=17.0, peAverage=17.0),
    _case("yield that displays as the low edge is worse", {
        "yieldState": "worse",
    }, dividendYield=8.996, yieldAverage=10.0, per=17.0, peAverage=17.0),
    _case("yield just above the displayed low edge is near", {
        "yieldState": "near",
    }, dividendYield=9.006, yieldAverage=10.0, per=17.0, peAverage=17.0),
    _case("P/E exactly on the cheap edge is better", {
        "peState": "better",
        "overallRecommendation": "strong_buy",
    }, per=15.3, peAverage=17.0),
    _case("P/E that displays as the cheap edge is better", {
        "peState": "better",
    }, per=15.34, peAverage=17.0),
    _case("P/E just above the displayed cheap edge is near", {
        "peState": "near",
        "overallRecommendation": "buy",
        "reason": "Yield above its median",
    }, per=15.36, peAverage=17.0),
    _case("P/E exactly on the rich edge is worse", {
        "peState": "worse",
        "overallRecommendation": "neutral",
        "reason": "Yield above its median but P/E above it",
    }, per=18.7, peAverage=17.0),
    _case("P/E that displays as the rich edge is worse", {
        "peState": "worse",
    }, per=18.66, peAverage=17.0),
    _case("P/E just under the displayed rich edge is near", {
        "peState": "near",
    }, per=18.64, peAverage=17.0),
    _case("one better and one near at the yield floor is buy", {
        "overallRecommendation": "buy",
        "reason": "Yield above its median",
    }, per=17.0, peAverage=17.0),
    _case("P/E better and yield near at the floor is buy", {
        "overallRecommendation": "buy",
        "yieldState": "near",
        "peState": "better",
        "reason": "P/E below its median",
    }, dividendYield=4.00, yieldAverage=4.00, per=13.0, peAverage=17.0),
    _case("both better but only the grower floor is buy", {
        "overallRecommendation": "buy",
        "reason": "Yield above its median and P/E below it",
    }, dividendYield=3.50, yieldAverage=3.00, yearsDividendRaised=5),
    _case("both better below the floor without five raises is neutral", {
        "overallRecommendation": "neutral",
        "reason": "Yield below 4%",
    }, dividendYield=3.50, yieldAverage=3.00, yearsDividendRaised=2),
    _case("yield that displays as 4.00 meets the floor", {
        "overallRecommendation": "strong_buy",
    }, dividendYield=3.9999, yieldAverage=3.00),
    _case("yield that displays as 3.99 uses the grower floor", {
        "overallRecommendation": "buy",
    }, dividendYield=3.994, yieldAverage=3.00, yearsDividendRaised=5),
    _case("yield under the grower floor is neutral even for a grower", {
        "overallRecommendation": "neutral",
        "reason": "Yield below 4%",
    }, dividendYield=2.90, yieldAverage=2.00, yearsDividendRaised=6),
    _case("a higher floor still lets a grower be a buy", {
        "overallRecommendation": "buy",
    }, dividendYield=3.20, yieldAverage=2.50, yieldFloor=5, yearsDividendRaised=5),
    _case("one better and one worse is neutral", {
        "overallRecommendation": "neutral",
        "reason": "Yield above its median but P/E above it",
    }, per=25.0, peAverage=17.0),
    _case("both near is neutral", {
        "overallRecommendation": "neutral",
        "yieldState": "near",
        "peState": "near",
        "reason": "Yield and P/E are near their medians",
    }, dividendYield=4.00, yieldAverage=4.00, per=17.0, peAverage=17.0),
    _case("yield worse and P/E near is overvalued", {
        "overallRecommendation": "avoid_overvalued",
        "reason": "Yield below its median",
    }, dividendYield=3.00, yieldAverage=4.00, per=17.0, peAverage=17.0),
    _case("P/E worse and yield near is overvalued", {
        "overallRecommendation": "avoid_overvalued",
        "reason": "P/E above its median",
    }, dividendYield=4.20, yieldAverage=4.00, per=22.0, peAverage=17.0),
    _case("both worse is overvalued", {
        "overallRecommendation": "avoid_overvalued",
        "reason": "Yield below its median and P/E above it",
    }, dividendYield=3.00, yieldAverage=4.00, per=22.0, peAverage=17.0),
    _case("fewer than three P/E years is near and can still be a buy", {
        "overallRecommendation": "buy",
        "peState": "near",
        "reason": "Yield above its median",
        "peLine": "P/E 13.0 · not enough history (near)",
    }, peYearsUsed=2),
    _case("short P/E history with a near yield is neutral", {
        "overallRecommendation": "neutral",
        "reason": "Yield near its median and P/E not enough history",
    }, dividendYield=4.00, yieldAverage=4.00, peYearsUsed=1),
    _case("missing yield history is near", {
        "yieldState": "near",
        "overallRecommendation": "buy",
        "reason": "P/E below its median",
    }, yieldAverage=None),
    _case("negative earnings make P/E worse", {
        "overallRecommendation": "neutral",
        "peState": "worse",
        "epsStatus": "negative",
        "reason": "Yield above its median but earnings are negative",
        "peLine": "P/E n/a · earnings are negative (worse)",
    }, per=None, epsStatus="negative"),
    _case("negative earnings and a near yield is overvalued", {
        "overallRecommendation": "avoid_overvalued",
        "reason": "Earnings are negative",
    }, dividendYield=4.00, yieldAverage=4.00, per=None, epsStatus="negative"),
    _case("missing earnings make P/E worse", {
        "overallRecommendation": "avoid_overvalued",
        "reason": "P/E is unavailable",
        "peLine": "P/E n/a · not available (worse)",
    }, dividendYield=4.10, yieldAverage=4.00, per=None, epsStatus="missing"),
    _case("a cut in the lookback fails the filter", {
        "overallRecommendation": "fails_filter",
        "reason": "Cut its dividend in 2023",
        "dividendCutYear": 2023,
    }, dividendCutYears=[2018, 2023]),
    _case("a cut outside the lookback does not fail", {
        "overallRecommendation": "strong_buy",
        "dividendCutYear": None,
    }, dividendCutYears=[2018], cutLookbackYears=5),
    _case("a shorter lookback can ignore a 2023 cut", {
        "overallRecommendation": "strong_buy",
    }, dividendCutYears=[2023], cutLookbackYears=2),
    _case("a non-payer stays no dividends even after a cut", {
        "overallRecommendation": "avoid_no_dividends",
        "yieldScore": "none",
        "reason": "Does not pay a dividend",
        "yieldLine": "Yield — · no dividend",
    }, dividendYield=None, dividendCutYears=[2023]),
    _case("a cash-flow warning does not change a strong buy", {
        "overallRecommendation": "strong_buy",
        "sustainabilityWarning": True,
    }, fcfPayout=140, fcfDeficit=False),
    _case("bank book and debt scores stay available as detail", {
        "sectorProfile": "bank",
        "bookScore": "buy",
        "debtScore": "safe",
        "overallRecommendation": "strong_buy",
    }, sector="Financial Services", industry="Banks - Regional", priceToBook=0.8, debtToEbitda=1.2),
    _case("holding payout is not applicable and does not block the label", {
        "sectorProfile": "holding",
        "payoutScore": "not_applicable",
        "bookScore": "not_applicable",
        "overallRecommendation": "strong_buy",
    }, sector="Financial Services", industry="Conglomerates"),
]


def _python_score(inp):
    scored = main.score_metrics(
        sector=inp.get("sector") or "",
        industry=inp.get("industry") or "",
        per=inp.get("per"),
        dividend_yield=inp.get("dividendYield"),
        debt_to_ebitda=inp.get("debtToEbitda"),
        price_to_book=inp.get("priceToBook"),
        payout_percent=inp.get("payoutRatio"),
        yield_average=inp.get("yieldAverage"),
        pe_average=inp.get("peAverage"),
        pe_years_used=inp.get("peYearsUsed"),
        years_raised=inp.get("yearsDividendRaised"),
        dividend_cut=inp.get("dividendCutRecent", False),
        dividend_cut_year=inp.get("dividendCutYear"),
        dividend_cut_years=inp.get("dividendCutYears"),
        eps_status=inp.get("epsStatus"),
        yield_samples=inp.get("yieldSamples"),
        pe_points=inp.get("pePoints"),
        as_of=inp.get("asOf"),
        yield_floor=inp.get("yieldFloor", 4),
        grower_floor=inp.get("growerFloor", 3),
        band_percent=inp.get("bandPercent", 10),
        average_years=inp.get("averageYears", 5),
        cut_lookback_years=inp.get("cutLookbackYears", 5),
        fcf_payout=inp.get("fcfPayout"),
        fcf_deficit=inp.get("fcfDeficit", False),
    )
    return {key: scored[key] for key in SCORE_KEYS}


def _javascript(payload):
    script = r"""
const fs = require("fs");
const scoring = require("./static/scoring.js");
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const scores = payload.cases.map((c) => scoring.scoreMetrics(c));
const averages = {
  yield: scoring.historicalYieldSamples(payload.prices, payload.dividends, payload.asOf, payload.years),
  pe: scoring.historicalPePoints(payload.prices, payload.eps, payload.asOf, payload.years),
};
averages.yieldAverage = scoring.averageYieldSamples(averages.yield, payload.asOf, 5);
averages.peAverage = scoring.averagePePoints(averages.pe, payload.asOf, 5);
averages.edge = scoring.historicalYieldSamples(payload.edgePrices, payload.edgeDividends, payload.edgeAsOf, 5);
process.stdout.write(JSON.stringify({ scores, averages }));
"""
    proc = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    return json.loads(proc.stdout)


def _series():
    prices = []
    dividends = []
    year = 2021
    while year <= 2025:
        month = 1
        while month <= 12:
            day = 28 if month == 2 else 30 if month in (4, 6, 9, 11) else 31
            prices.append({"date": f"{year}-{month:02d}-{day:02d}", "close": 100.0})
            if month in (3, 6, 9, 12):
                dividends.append({"date": f"{year}-{month:02d}-15", "amount": 1.0})
            month += 1
        year += 1
    # A 2020 dividend keeps the first samples' trailing year full.
    for month in (3, 6, 9, 12):
        dividends.append({"date": f"2020-{month:02d}-15", "amount": 1.0})
    eps = [
        {"date": "2021-12-31", "eps": 5.0},
        {"date": "2022-12-31", "eps": 5.0},
        {"date": "2023-12-31", "eps": -1.0},
        {"date": "2024-12-31", "eps": 5.0},
        {"date": "2025-12-31", "eps": 5.0},
    ]
    return prices, dividends, eps


def test_python_and_javascript_agree():
    prices, dividends, eps = _series()
    payload = {
        "cases": [case["input"] for case in CASES],
        "prices": prices,
        "dividends": dividends,
        "eps": eps,
        "asOf": "2026-01-15",
        "years": 5,
        "edgePrices": [{"date": "2025-06-15", "close": 100.0}],
        "edgeDividends": [{"date": "2024-06-15", "amount": 2.0}, {"date": "2024-06-16", "amount": 1.0}],
        "edgeAsOf": "2025-06-20",
    }
    js = _javascript(payload)
    assert len(js["scores"]) == len(CASES)
    for case, got in zip(CASES, js["scores"]):
        py = _python_score(case["input"])
        js_view = {key: got[key] for key in SCORE_KEYS}
        assert py == js_view, f"{case['name']}\n python={py}\n js={js_view}"
        for key, value in case["expected"].items():
            assert py[key] == value, f"{case['name']} {key}: {py[key]} != {value}"

    py_samples = main.historical_yield_samples(prices, dividends, "2026-01-15", years=5)
    py_avg, py_months = main.average_yield_samples(py_samples, "2026-01-15", 5)
    assert py_samples == js["averages"]["yield"]
    assert py_months == 60
    assert py_avg == 4.0
    assert js["averages"]["yieldAverage"]["average"] == 4.0
    assert js["averages"]["yieldAverage"]["monthsUsed"] == 60
    # Every monthly sample of this flat series is a 4% trailing yield.
    assert {sample["yield"] for sample in py_samples} == {4.0}

    py_points = main.historical_pe_points(prices, eps, "2026-01-15", years=5)
    py_pe, py_years = main.average_pe_points(py_points, "2026-01-15", 5)
    assert py_points == js["averages"]["pe"]
    # 2023 is negative EPS, so it is not a P/E year.
    assert py_years == 4
    assert py_pe == 20.0
    assert js["averages"]["peAverage"]["yearsUsed"] == 4
    assert "2023-12-31" not in {point["date"] for point in py_points}

    short_pe, short_years = main.average_pe_points(
        [{"date": "2024-12-31", "pe": 12.0}, {"date": "2025-12-31", "pe": 14.0}],
        "2026-01-15",
        5,
    )
    assert short_years == 2
    assert short_pe == 13.0
    scored = main.score_metrics(
        dividend_yield=4.8,
        per=12.0,
        yield_average=3.9,
        pe_points=[{"date": "2024-12-31", "pe": 12.0}, {"date": "2025-12-31", "pe": 14.0}],
        pe_years_used=99,
        eps_status="ok",
        as_of="2026-01-15",
        years_raised=5,
    )
    assert scored["peYearsUsed"] == 2
    assert scored["peState"] == "near"
    assert "not enough history" in scored["peLine"]

    edge = main.historical_yield_samples(
        payload["edgePrices"], payload["edgeDividends"], payload["edgeAsOf"], years=5,
    )
    assert edge == js["averages"]["edge"]
    # 2024-06-15 is exactly 365 days before 2025-06-15, so only the next day counts.
    assert edge == [{"date": "2025-06-15", "yield": 1.0}]


def test_score_stock_uses_trailing_earnings():
    info = {
        "sector": "Communication Services",
        "industry": "Telecom Services",
        "trailingPE": 13.0,
        "trailingEps": 3.0,
        "dividendRate": 4.8,
        "currentPrice": 100.0,
        "payoutRatio": 0.55,
        "priceToBook": 1.4,
    }
    scores = main.score_stock(
        info,
        debt_to_ebitda=2.0,
        settings={"yieldFloor": 4, "growerFloor": 3, "bandPercent": 10, "averageYears": 5, "cutLookbackYears": 5},
        yield_average=3.9,
        pe_average=17.0,
        pe_years_used=4,
        years_raised=5,
        as_of=AS_OF,
    )
    assert main.current_pe_status(info) == ("ok", 13.0)
    assert scores["overallRecommendation"] == "strong_buy"

    negative = dict(info)
    negative["trailingEps"] = -0.4
    negative["trailingPE"] = None
    neg = main.score_stock(negative, 2.0, yield_average=3.9, pe_average=17.0, pe_years_used=4, as_of=AS_OF)
    assert neg["epsStatus"] == "negative"
    assert neg["peState"] == "worse"
    assert neg["overallRecommendation"] == "neutral"

    missing = dict(info)
    missing.pop("trailingEps")
    missing.pop("trailingPE")
    missing["forwardPE"] = 9.0
    gone = main.score_stock(missing, 2.0, yield_average=3.9, as_of=AS_OF)
    assert gone["epsStatus"] == "missing"
    assert gone["peState"] == "worse"


def test_settings_query_names():
    assert main.resolve_score_settings()["yieldFloor"] == 4.0
    assert main.resolve_score_settings(min_yield=5, max_per=12)["yieldFloor"] == 5.0
    camel = main.resolve_score_settings(yieldFloor=4.5, growerFloor=2.5, bandPercent=15, averageYears=7, cutLookbackYears=3)
    assert camel == {
        "yieldFloor": 4.5,
        "growerFloor": 2.5,
        "bandPercent": 15.0,
        "averageYears": 7,
        "cutLookbackYears": 3,
    }
    route = next(r for r in main.app.routes if getattr(r, "path", None) == "/api/analyze/{ticker}")
    names = {p.alias or p.name for p in route.dependant.query_params}
    assert {"yieldFloor", "growerFloor", "bandPercent", "averageYears", "cutLookbackYears"} <= names
    assert {"min_yield", "minYield"} <= names


def test_window_is_the_median_over_ten_years_by_default():
    assert main.default_score_settings()["averageYears"] == 10
    samples = [
        {"date": "2024-01-31", "yield": 1.0},
        {"date": "2024-02-29", "yield": 2.0},
        {"date": "2024-03-31", "yield": 100.0},
    ]
    value, count = main.average_yield_samples(samples, "2024-06-15", 5)
    assert count == 3
    assert value == 2.0
    points = [
        {"date": "2021-12-31", "pe": 10.0},
        {"date": "2022-12-31", "pe": 12.0},
        {"date": "2023-12-31", "pe": 14.0},
        {"date": "2024-12-31", "pe": 40.0},
    ]
    pe, years = main.average_pe_points(points, "2025-06-15", 5)
    assert years == 4
    assert pe == 13.0
    script = r"""
const scoring = require("./static/scoring.js");
const yieldAvg = scoring.averageYieldSamples([
  { date: "2024-01-31", yield: 1 },
  { date: "2024-02-29", yield: 2 },
  { date: "2024-03-31", yield: 100 },
], "2024-06-15", 5);
const peAvg = scoring.averagePePoints([
  { date: "2021-12-31", pe: 10 },
  { date: "2022-12-31", pe: 12 },
  { date: "2023-12-31", pe: 14 },
  { date: "2024-12-31", pe: 40 },
], "2025-06-15", 5);
process.stdout.write(JSON.stringify({ yield: yieldAvg.average, pe: peAvg.average }));
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, cwd=ROOT, check=False)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    got = json.loads(proc.stdout)
    assert got["yield"] == 2
    assert got["pe"] == 13


if __name__ == "__main__":
    test_python_and_javascript_agree()
    test_score_stock_uses_trailing_earnings()
    test_settings_query_names()
    test_window_is_the_median_over_ten_years_by_default()
    print(f"All scoring tests passed ({len(CASES)} cases, Python and JavaScript).")
