"""My Portfolio income, FX, withholding, and the 12-month dividend calendar.

Run: python tests/test_portfolio.py

Share counts stay in the browser. These tests use made-up amounts only.
"""
import asyncio
import datetime
import json
import subprocess
import sys
import threading
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
import yahoo_cache


ROOT = Path(__file__).resolve().parents[1]
AS_OF = datetime.date(2026, 11, 28)


def _dates(start, step, count):
    cursor = start
    found = []
    for _ in range(count):
        found.append(cursor)
        cursor = main._add_months(cursor, step)
    return found


def _plan(dates, amount, info, price=40.0):
    series = {day: amount for day in dates}
    return main.dividend_income_plan(info, series, price, as_of=AS_OF)


def _ex_dates(plan):
    return [item["exDate"] for item in plan["payments"]]


def test_fx_pair_and_conversion():
    assert main.fx_pair_to_aud("USD") == "USDAUD=X"
    assert main.fx_pair_to_aud("eur") == "EURAUD=X"
    assert main.fx_pair_to_aud("GBP") == "GBPAUD=X"
    assert main.fx_pair_to_aud("GBp") == "GBPAUD=X"
    assert main.fx_pair_to_aud("AUD") is None
    assert main.fx_pair_to_aud("aud") is None
    assert main.fx_pair_to_aud("") is None
    assert main.fx_pair_to_aud("US") is None
    assert main.fx_pair_to_aud(None) is None

    assert main.convert_to_aud(10, 1.5) == 15
    assert main.convert_to_aud(0, 1.5) == 0
    assert main.convert_to_aud(10, None) is None
    assert main.convert_to_aud(None, 1.5) is None
    assert main.convert_to_aud(10, 0) is None
    assert main.convert_to_aud(10, -2) is None
    assert main.quote_currency("GBp") == ("GBP", 0.01)
    assert main.quote_currency("EUR") == ("EUR", 1.0)


def test_withholding_on_annual_income():
    row = main.holding_income(2.5, 10, 19, 1.5, price=40)
    assert row["gross"] == 25
    assert row["net"] == 20.25
    assert row["grossAud"] == 37.5
    assert row["netAud"] == 30.375
    assert row["marketValue"] == 400
    assert row["marketValueAud"] == 600
    assert row["yieldPercent"] == 6.25

    # 60 is clamped to 50, same as the settings field. 19.6 is the whole number 19.
    assert main.holding_income(2.5, 10, 60, 1)["net"] == 12.5
    assert main.holding_income(2.5, 10, "19.6", 1)["net"] == 20.25
    assert main.holding_income(2.5, 10, None, 1)["net"] == 20.25
    assert main.holding_income(2.5, 10, 0, 1)["net"] == 25
    assert main.holding_income(2.5, 10, "nope", 1)["net"] == 20.25

    # Fractional shares.
    fractional = main.holding_income(1.2, 2.5, 0, 2, price=10)
    assert fractional["gross"] == 3
    assert fractional["grossAud"] == 6
    assert fractional["marketValue"] == 25

    missing_rate = main.holding_income(None, 10, 19, 1.5, price=40)
    assert missing_rate["gross"] is None
    assert missing_rate["grossAud"] is None
    assert missing_rate["marketValueAud"] == 600
    assert missing_rate["yieldPercent"] is None

    assert main.holding_income(2, 0, 19, 1)["gross"] is None
    assert main.holding_income(2, -3, 19, 1)["gross"] is None
    native = main.holding_income(2, 4, 19, None)
    assert native["gross"] == 8
    assert native["net"] == 6.48
    assert native["grossAud"] is None
    assert native["netAud"] is None

    assert main.portfolio_yield(1000, 40) == 4
    assert main.portfolio_yield(1000, 0) == 0
    assert main.portfolio_yield(None, 40) is None
    assert main.portfolio_yield(0, 40) is None
    assert main.portfolio_yield(1000, None) is None

    complete = main.portfolio_summary([row])
    assert complete["complete"] is True
    assert complete["yieldPercent"] == 6.25
    assert complete["grossAud"] == 37.5

    partial = main.holding_income(2, 10, 19, None, price=20)
    summary = main.portfolio_summary([row, partial])
    assert summary["complete"] is False
    assert summary["yieldPercent"] is None
    assert summary["grossAud"] == 37.5
    assert summary["marketValueAud"] == 600

    zero = main.holding_income(0, 10, 19, 2, price=5)
    zero_summary = main.portfolio_summary([zero])
    assert zero["gross"] == 0
    assert zero["yieldPercent"] == 0
    assert zero_summary["yieldPercent"] == 0
    assert zero_summary["complete"] is True
    assert main.portfolio_summary([])["yieldPercent"] is None


def test_calendar_for_each_frequency():
    monthly_dates = _dates(datetime.date(2025, 6, 15), 1, 18)
    monthly = _plan(monthly_dates, 0.10, {"currency": "USD", "dividendRate": 1.20})
    assert monthly_dates[-1] == datetime.date(2026, 11, 15)
    assert monthly["frequency"] == 12
    assert monthly["frequencyLabel"] == "monthly"
    assert monthly["forwardAnnualPerShare"] == 1.2
    assert monthly["forwardSource"] == "rate"
    assert _ex_dates(monthly) == [
        main._add_months(datetime.date(2026, 11, 15), i).isoformat() for i in range(1, 13)
    ]
    assert len(monthly["payments"]) == 12
    assert all(item["status"] == "projected" for item in monthly["payments"])
    assert all(item["amountPerShare"] == 0.1 for item in monthly["payments"])
    assert monthly["payments"][0]["month"] == "2026-12"
    assert monthly["payments"][-1]["month"] == "2027-11"

    quarterly_dates = _dates(datetime.date(2024, 2, 15), 3, 12)
    quarterly = _plan(quarterly_dates, 0.50, {"currency": "EUR", "dividendRate": 2})
    assert quarterly_dates[-1] == datetime.date(2026, 11, 15)
    assert quarterly["frequency"] == 4
    assert quarterly["frequencyLabel"] == "quarterly"
    assert quarterly["currency"] == "EUR"
    assert _ex_dates(quarterly) == ["2027-02-15", "2027-05-15", "2027-08-15", "2027-11-15"]
    assert [item["amountPerShare"] for item in quarterly["payments"]] == [0.5, 0.5, 0.5, 0.5]

    # A supplemental crammed against a regular date does not turn the payer monthly.
    special = dict(zip(quarterly_dates, [0.50] * len(quarterly_dates)))
    special[datetime.date(2026, 5, 20)] = 2.0
    special_plan = main.dividend_income_plan(
        {"currency": "USD", "dividendRate": 2}, special, 40, as_of=AS_OF,
    )
    assert special_plan["frequency"] == 4
    assert _ex_dates(special_plan) == _ex_dates(quarterly)
    assert special_plan["payments"][0]["amountPerShare"] == 0.5

    semi_dates = _dates(datetime.date(2024, 3, 1), 6, 6)
    semi = _plan(semi_dates, 0.50, {"currency": "USD", "dividendRate": 1})
    assert semi_dates[-1] == datetime.date(2026, 9, 1)
    assert semi["frequency"] == 2
    assert semi["frequencyLabel"] == "semiannual"
    assert _ex_dates(semi) == ["2027-03-01", "2027-09-01"]

    # A short February must not drag every later payment off the original day.
    anchored = [main._add_months(datetime.date(2026, 1, 31), n) for n in range(10)]
    month_end = _plan(anchored, 0.10, {"currency": "USD", "dividendRate": 1.20})
    assert anchored[-1] == datetime.date(2026, 10, 31)
    assert [item["exDate"] for item in month_end["payments"][:4]] == [
        "2026-11-30", "2026-12-31", "2027-01-31", "2027-02-28",
    ]
    assert month_end["payments"][4]["exDate"] == "2027-03-31"
    assert len(month_end["payments"]) == 12
    assert month_end["payments"][-1]["exDate"] == "2027-10-31"

    # An old annual cadence must not hide a recent quarterly one.
    switched = {}
    for year in range(2016, 2023):
        switched[datetime.date(year, 4, 20)] = 1.0
    for day in _dates(datetime.date(2024, 2, 15), 3, 12):
        switched[day] = 0.40
    switched_plan = main.dividend_income_plan(
        {"currency": "EUR", "dividendRate": 1.6}, switched, 50, as_of=AS_OF,
    )
    assert switched_plan["frequency"] == 4
    assert _ex_dates(switched_plan) == ["2027-02-15", "2027-05-15", "2027-08-15", "2027-11-15"]

    annual_dates = _dates(datetime.date(2022, 6, 20), 12, 5)
    annual = _plan(annual_dates, 1.25, {"currency": "USD", "dividendRate": 1.25})
    assert annual_dates[-1] == datetime.date(2026, 6, 20)
    assert annual["frequency"] == 1
    assert annual["frequencyLabel"] == "annual"
    assert _ex_dates(annual) == ["2027-06-20"]
    assert annual["payments"][0]["amountPerShare"] == 1.25


def test_announced_date_history_fallback_and_missing_data():
    dates = _dates(datetime.date(2024, 2, 15), 3, 12)
    info = {
        "currency": "USD",
        "dividendRate": 2,
        "exDividendDate": "2027-02-10",
        "dividendDate": "2027-03-01",
    }
    plan = _plan(dates, 0.50, info)
    first, second = plan["payments"][0], plan["payments"][1]
    assert first["status"] == "announced"
    assert first["exDate"] == "2027-02-10"
    assert first["payDate"] == "2027-03-01"
    assert first["month"] == "2027-03"
    assert second["status"] == "projected"
    assert second["exDate"] == "2027-05-15"
    # Pay lag is 19 days, so the May ex-date is collected in June.
    assert second["payDate"] == "2027-06-03"
    assert second["month"] == "2027-06"
    assert plan["payments"][-1]["exDate"] == "2027-11-15"
    assert plan["payments"][-1]["month"] == "2027-12"

    stamp = datetime.datetime(2027, 2, 10, tzinfo=datetime.timezone.utc).timestamp()
    stamped = _plan(dates, 0.50, {"currency": "USD", "dividendRate": 2, "exDividendDate": stamp})
    assert stamped["payments"][0]["status"] == "announced"
    assert stamped["payments"][0]["exDate"] == "2027-02-10"

    past = _plan(dates, 0.50, {"currency": "USD", "dividendRate": 2, "exDividendDate": "2020-01-01"})
    assert past["payments"][0]["status"] == "projected"
    assert past["payments"][0]["exDate"] == "2027-02-15"

    stale = _plan(
        [datetime.date(2018, 2, 15), datetime.date(2018, 5, 15), datetime.date(2018, 8, 15)],
        0.50,
        {"currency": "USD", "dividendRate": 2},
    )
    assert stale["payments"] == []
    assert stale["forwardAnnualPerShare"] == 2
    assert stale["forwardSource"] == "rate"

    from_history = _plan(dates, 0.50, {"currency": "USD"})
    assert from_history["forwardSource"] == "history"
    assert from_history["forwardAnnualPerShare"] == 2
    assert len(from_history["payments"]) == 4

    lone = main.dividend_income_plan(
        {"currency": "USD", "dividendRate": 1.5},
        {datetime.date(2026, 11, 1): 0.4},
        20,
        as_of=AS_OF,
    )
    assert lone["frequency"] is None
    assert lone["payments"] == []
    assert lone["forwardAnnualPerShare"] == 1.5

    class Boom:
        def __len__(self):
            raise RuntimeError("history unavailable")

    missing = main.dividend_income_plan(None, None, None, as_of=AS_OF)
    assert missing["payments"] == []
    assert missing["forwardAnnualPerShare"] is None
    assert missing["currency"] is None
    broken = main.dividend_income_plan({"currency": "USD", "dividendRate": 1}, Boom(), 10, as_of=AS_OF)
    assert broken["forwardAnnualPerShare"] == 1
    assert broken["payments"] == []
    assert main.dividend_income_plan({"currency": "EUR"}, [], None, as_of=AS_OF)["payments"] == []

    pence_price = 2500
    pence_info = {"currency": "GBp", "dividendRate": 80}
    in_pounds = _plan(dates, 0.20, pence_info, price=pence_price)
    assert in_pounds["currency"] == "GBP"
    assert in_pounds["currentPrice"] == 25
    assert in_pounds["forwardAnnualPerShare"] == 0.8
    assert in_pounds["payments"][0]["amountPerShare"] == 0.2
    in_pence = _plan(dates, 20, pence_info, price=pence_price)
    assert in_pence["payments"][0]["amountPerShare"] == 0.2
    assert in_pence["forwardAnnualPerShare"] == 0.8

    assert main.coerce_market_date(None) is None
    assert main.coerce_market_date("nope") is None
    assert main.coerce_market_date("2027-02-10 09:30:00") == datetime.date(2027, 2, 10)

    months = main.calendar_month_totals(
        [
            {"month": "2027-03", "amountPerShare": 0.5, "status": "announced"},
            {"month": "2027-06", "amountPerShare": 0.5, "status": "projected"},
        ],
        10,
        19,
        1.5,
    )
    assert months[0]["month"] == "2027-03"
    assert months[0]["gross"] == 5
    assert abs(months[0]["net"] - 4.05) < 1e-9
    assert months[0]["grossAud"] == 7.5
    assert abs(months[0]["netAud"] - 6.075) < 1e-9
    assert months[0]["announced"] is True
    assert months[0]["projected"] is False
    assert months[1]["projected"] is True
    no_fx = main.calendar_month_totals(months and [
        {"month": "2027-03", "amountPerShare": 0.5, "status": "projected"},
    ], 10, 19, None)
    assert no_fx[0]["gross"] == 5
    assert no_fx[0]["grossAud"] is None
    assert main.calendar_month_totals([], 10, 19, 1.5) == []
    assert main.calendar_month_totals([{"month": "2027-03", "amountPerShare": 1}], None, 19, 1) == []


def test_fx_rate_is_cached_once_per_pair():
    yahoo_cache.clear_market_cache()
    calls = []

    class FxTicker:
        def __init__(self, symbol):
            self.symbol = str(symbol)
            calls.append(self.symbol)

        @property
        def fast_info(self):
            if self.symbol.endswith("=X"):
                return {"last_price": 1.55}
            return None

        @property
        def info(self):
            raise AssertionError("a fast_info quote must not fall through to info")

    original = yahoo_cache.yf.Ticker
    yahoo_cache.yf.Ticker = FxTicker
    try:
        assert main.aud_per_currency_unit("AUD") == 1.0
        assert calls == []
        assert main.aud_per_currency_unit("usd") == 1.55
        assert main.aud_per_currency_unit("USD") == 1.55
        assert calls == ["USDAUD=X"]
        assert main.aud_per_currency_unit("EUR") == 1.55
        assert calls == ["USDAUD=X", "EURAUD=X"]
    finally:
        yahoo_cache.yf.Ticker = original
        yahoo_cache.clear_market_cache()

    yahoo_cache.clear_market_cache()
    calls.clear()

    class EmptyFx:
        def __init__(self, symbol):
            calls.append(str(symbol))

        @property
        def fast_info(self):
            return {}

        @property
        def info(self):
            return {}

    yahoo_cache.yf.Ticker = EmptyFx
    try:
        assert main.aud_per_currency_unit("USD") is None
        assert main.aud_per_currency_unit("USD") is None
        assert calls == ["USDAUD=X"]
    finally:
        yahoo_cache.yf.Ticker = original
        yahoo_cache.clear_market_cache()


def _install_batch_ticker(recorder):
    class Ticker:
        def __init__(self, symbol):
            self.symbol = str(symbol)
            recorder.append(self.symbol)

        @property
        def fast_info(self):
            if self.symbol.endswith("=X"):
                return {"last_price": 1.6 if "EUR" in self.symbol else 1.5}
            return None

        @property
        def info(self):
            if self.symbol.endswith("=X"):
                raise AssertionError("FX should be served from fast_info")
            price = 40.0
            currency = "EUR" if self.symbol.upper().endswith(".PA") else "USD"
            return {
                "quoteType": "EQUITY",
                "longName": "Example Co",
                "currentPrice": price,
                "regularMarketPrice": price,
                "currency": currency,
                "sector": "Industrials",
                "industry": "Specialty Industrial Machinery",
                "dividendRate": 2.0,
                "trailingPE": 12,
                "payoutRatio": 0.5,
                "priceToBook": 1.2,
                "totalDebt": 10,
                "ebitda": 20,
            }

        @property
        def dividends(self):
            today = datetime.date.today()
            last = datetime.date(today.year, today.month, 15)
            if last >= today:
                last = main._add_months(last, -3)
            dates = [last]
            cursor = last
            for _ in range(11):
                cursor = main._add_months(cursor, -3)
                dates.append(cursor)
            index = [pd.Timestamp(day) for day in dates]
            return pd.Series([0.5] * len(index), index=index)

        @property
        def cashflow(self):
            return None

        @property
        def calendar(self):
            raise AssertionError("the light refresh must not download the dividend calendar")

        def history(self, **kwargs):
            raise AssertionError("the light refresh must not download price history")

    main.yf.Ticker = Ticker
    yahoo_cache.yf.Ticker = Ticker


def test_light_batch_fetches_each_fx_pair_once_and_skips_the_calendar():
    recorder = []
    original = main.yf.Ticker
    yahoo_cache.clear_market_cache()
    _install_batch_ticker(recorder)
    try:
        async def collect(symbols):
            rows = []
            async for item in main.iter_watchlist_rows(symbols, 4, 15, False):
                rows.append(item)
            return rows

        rows = asyncio.run(collect(["aapl", "msft", "SAN.PA", "aapl"]))
        by_symbol = {row["symbol"]: row for row in rows}
        assert set(by_symbol) == {"aapl", "msft", "SAN.PA"}
        assert all(row["ok"] for row in by_symbol.values())
        usd = by_symbol["aapl"]["data"]["dividendPlan"]
        eur = by_symbol["SAN.PA"]["data"]["dividendPlan"]
        assert usd["currency"] == "USD"
        assert usd["audPerUnit"] == 1.5
        assert usd["forwardAnnualPerShare"] == 2.0
        assert usd["frequency"] == 4
        assert len(usd["payments"]) == 4
        assert eur["currency"] == "EUR"
        assert eur["audPerUnit"] == 1.6
        fx_calls = [name for name in recorder if name.endswith("=X")]
        assert sorted(fx_calls) == ["EURAUD=X", "USDAUD=X"]

        before = len(recorder)
        warm = asyncio.run(collect(["AAPL", "MSFT", "SAN.PA"]))
        assert all(item["ok"] for item in warm)
        assert len(recorder) == before
    finally:
        main.yf.Ticker = original
        yahoo_cache.yf.Ticker = original
        yahoo_cache.clear_market_cache()


def _browser_math():
    script = r"""
const p = require("./static/portfolio.js");

function store(initial) {
  const data = Object.assign({}, initial || {});
  return {
    getItem(key) {
      return Object.prototype.hasOwnProperty.call(data, key) ? data[key] : null;
    },
    setItem(key, value) { data[key] = String(value); },
    snapshot() { return data[p.HOLDINGS_STORAGE_KEY]; },
  };
}

const income = p.holdingIncome(2.5, 10, 19, 1.5, 40);
const clamped = p.holdingIncome(2.5, 10, 60, 1, 40);
const fraction = p.holdingIncome(2.5, 10, "19.6", 1, 40);
const missingFx = p.holdingIncome(2, 4, 19, null, 20);
const summary = p.portfolioSummary([income, missingFx]);
const months = p.calendarMonths([
  { month: "2027-03", amountPerShare: 0.5, status: "announced" },
  { month: "2027-06", amountPerShare: 0.5, status: "projected" },
], 10, 19, 1.5);
const combined = p.combineCalendarAud([
  { payments: [{ month: "2027-03", amountPerShare: 1, status: "projected" }], shares: 2, fx: 1.5 },
  { payments: [{ month: "2027-03", amountPerShare: 1, status: "announced" }], shares: 4, fx: null },
], 0);

const memory = store();
const saved = p.upsertHolding([], { symbol: "san.pa", shares: "2,25", companyName: "Example" });
p.writeHoldings(memory, saved.holdings);
const again = p.upsertHolding(p.readHoldings(memory), { symbol: "SAN.PA", shares: 3 });
const removed = p.removeHolding(again.holdings, "san.pa");
const junk = store({ [p.HOLDINGS_STORAGE_KEY]: JSON.stringify([
  { symbol: "AAPL", shares: 1 },
  { symbol: "nope symbol", shares: 2 },
  { symbol: "AAPL", shares: 9 },
  { shares: 4 },
]) });

process.stdout.write(JSON.stringify({
  shares: {
    blank: p.parseShareCount(""),
    junk: p.parseShareCount("abc"),
    zero: p.parseShareCount("0"),
    negative: p.parseShareCount("-2"),
    fraction: p.parseShareCount("10.5"),
    comma: p.parseShareCount("2,25"),
    thousands: p.parseShareCount("1,000.5"),
    european: p.parseShareCount("1.000,5"),
    big: p.parseShareCount("1000000001"),
  },
  symbols: {
    ok: p.parseHoldingSymbol("san.pa"),
    brk: p.parseHoldingSymbol("brk-b"),
    empty: p.parseHoldingSymbol("  "),
    bad: p.parseHoldingSymbol("AA PL"),
  },
  income,
  clampedNet: clamped.net,
  fractionNet: fraction.net,
  missingFxAud: missingFx.grossAud,
  missingFxGross: missingFx.gross,
  summary,
  months,
  combined,
  stored: p.readHoldings(memory).map(item => ({ symbol: item.symbol, shares: item.shares, companyName: item.companyName })),
  replaced: again.holdings.map(item => item.shares),
  removed: removed.length,
  junk: p.readHoldings(junk).map(item => ({ symbol: item.symbol, shares: item.shares })),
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
    return json.loads(proc.stdout)


def test_browser_holdings_match_the_income_math():
    result = _browser_math()
    assert result["shares"]["blank"]["ok"] is False
    assert result["shares"]["junk"]["ok"] is False
    assert result["shares"]["zero"]["ok"] is False
    assert result["shares"]["negative"]["ok"] is False
    assert result["shares"]["fraction"] == {"ok": True, "shares": 10.5}
    assert result["shares"]["comma"] == {"ok": True, "shares": 2.25}
    assert result["shares"]["thousands"] == {"ok": True, "shares": 1000.5}
    assert result["shares"]["european"] == {"ok": True, "shares": 1000.5}
    assert result["shares"]["big"]["ok"] is False
    assert result["symbols"]["ok"] == {"ok": True, "symbol": "SAN.PA"}
    assert result["symbols"]["brk"] == {"ok": True, "symbol": "BRK-B"}
    assert result["symbols"]["empty"]["ok"] is False
    assert result["symbols"]["bad"]["ok"] is False

    py = main.holding_income(2.5, 10, 19, 1.5, 40)
    for key in ("gross", "net", "grossAud", "netAud", "marketValue", "marketValueAud", "yieldPercent"):
        assert result["income"][key] == py[key]
    assert result["clampedNet"] == 12.5
    assert result["fractionNet"] == 20.25
    assert result["missingFxGross"] == 8
    assert result["missingFxAud"] is None
    assert result["summary"]["complete"] is False
    assert result["summary"]["yieldPercent"] is None
    assert result["summary"]["grossAud"] == 37.5

    assert result["months"][0]["gross"] == 5
    assert abs(result["months"][0]["net"] - 4.05) < 1e-9
    assert result["months"][0]["grossAud"] == 7.5
    assert abs(result["months"][0]["netAud"] - 6.075) < 1e-9
    assert result["months"][0]["announced"] is True
    assert result["combined"]["incomplete"] is True
    march = result["combined"]["months"][0]
    assert march["month"] == "2027-03"
    assert march["incomplete"] is True
    assert march["grossAud"] == 3
    assert march["announced"] is True
    assert march["projected"] is True

    assert result["stored"] == [{"symbol": "SAN.PA", "shares": 2.25, "companyName": "Example"}]
    assert result["replaced"] == [3]
    assert result["removed"] == 0
    assert result["junk"] == [{"symbol": "AAPL", "shares": 1}]


if __name__ == "__main__":
    test_fx_pair_and_conversion()
    test_withholding_on_annual_income()
    test_calendar_for_each_frequency()
    test_announced_date_history_fallback_and_missing_data()
    test_fx_rate_is_cached_once_per_pair()
    test_light_batch_fetches_each_fx_pair_once_and_skips_the_calendar()
    test_browser_holdings_match_the_income_math()
    print("All portfolio tests passed.")
