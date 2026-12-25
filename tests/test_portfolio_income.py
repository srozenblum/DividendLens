"""Forward dividend income, AUD conversion, and withholding on a holding.

Run: python tests/test_portfolio_income.py

The annual figure is the forward dividend per share times the shares.
Net uses the single withholding rate in static/withholding.js. A missing
price, rate, or share count is n/a and does not raise.
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main

ROOT = Path(__file__).resolve().parents[1]


def test_income_is_forward_dividend_times_shares():
    assert abs(main.scale_by_shares(2.12, 10) - 21.2) < 1e-9
    assert abs(main.scale_by_shares(2.12, 0.5) - 1.06) < 1e-9
    # A fractional holding is a real quantity, not rounded away.
    assert abs(main.scale_by_shares(1.5, 1 / 3) - 0.5) < 1e-9


def test_income_rejects_missing_or_unusable_inputs():
    assert main.scale_by_shares(None, 10) is None
    assert main.scale_by_shares(2.0, None) is None
    assert main.scale_by_shares(2.0, 0) is None
    assert main.scale_by_shares(2.0, -4) is None
    assert main.scale_by_shares(-1, 10) is None
    assert main.scale_by_shares("nope", 10) is None
    assert main.scale_by_shares(float("nan"), 10) is None


def test_yield_is_income_over_market_value():
    # 21.20 of dividends on 1,000 of stock is 2.12%.
    assert abs(main.yield_on_value(21.2, 1000) - 2.12) < 1e-9
    assert main.yield_on_value(None, 1000) is None
    assert main.yield_on_value(21.2, None) is None
    assert main.yield_on_value(21.2, 0) is None
    assert main.yield_on_value(0, 1000) == 0


def test_aud_conversion_uses_the_pair_and_pence():
    pairs = {"USD": 1.50, "EUR": 1.64, "GBP": 1.97}
    assert main.quote_to_aud_rate("USD", pairs) == 1.50
    assert main.quote_to_aud_rate("EUR", pairs) == 1.64
    assert main.quote_to_aud_rate("AUD", pairs) == 1.0
    assert main.quote_to_aud_rate("aud", {}) == 1.0
    # A London quote is in pence. One penny is a hundredth of the pound pair.
    assert abs(main.quote_to_aud_rate("GBp", pairs) - 0.0197) < 1e-12
    assert main.quote_to_aud_rate("CHF", pairs) is None
    assert main.quote_to_aud_rate("", pairs) is None
    assert main.quote_to_aud_rate("USD", None) is None
    assert main.convert_money(100, 1.50) == 150
    assert main.convert_money(None, 1.50) is None
    assert main.convert_money(100, None) is None
    assert main.convert_money(100, 0) is None


def test_gbp_dividend_rate_is_scaled_into_pence():
    """Shell-style quote: price and history in pence, dividendRate in pounds."""
    info = {
        "currency": "GBp",
        "currentPrice": 3643.0,
        "dividendRate": 1.19,
        "dividendYield": 3.27,
    }
    # Four payments of about 29 pence. The rate 1.19 is £1.19, which is 119p.
    divs = _series([(2026, 2, 19, 27.87), (2026, 5, 21, 29.18), (2026, 8, 13, 28.92), (2026, 11, 12, 29.82)])
    plan = main.dividend_income_plan(info, divs, as_of="2026-11-29")
    assert plan["currency"] == "GBp"
    assert plan["price"] == 3643.0
    assert abs(plan["annualDividendPerShare"] - 119.0) < 1e-6
    assert plan["frequency"] == 4
    # Ten shares: 1,190 pence gross, then the pence rate into AUD.
    gross = main.scale_by_shares(plan["annualDividendPerShare"], 10)
    assert abs(gross - 1190.0) < 1e-6
    aud = main.convert_money(gross, main.quote_to_aud_rate("GBp", {"GBP": 1.97}))
    assert abs(aud - 23.443) < 1e-6


def test_forward_rate_wins_when_it_is_already_in_the_quote_currency():
    info = {"currency": "USD", "currentPrice": 40.0, "dividendRate": 2.4, "dividendYield": 6.0}
    divs = _series([(2026, 3, 15, 0.6), (2026, 6, 15, 0.6), (2026, 9, 15, 0.6)])
    plan = main.dividend_income_plan(info, divs, as_of="2026-11-29")
    assert plan["annualDividendPerShare"] == 2.4
    assert plan["frequency"] == 4


def test_missing_market_data_does_not_raise():
    class Boom:
        def __len__(self):
            raise RuntimeError("history unavailable")

        def items(self):
            raise RuntimeError("history unavailable")

    empty = main.dividend_income_plan(None, None, as_of="2026-11-29")
    assert empty["annualDividendPerShare"] is None
    assert empty["price"] is None
    assert empty["payments"] == []
    assert len(empty["months"]) == 12

    rate_only = main.dividend_income_plan(
        {"currency": "EUR", "currentPrice": 50.0, "dividendRate": 2.0},
        None,
        as_of="2026-11-29",
    )
    assert rate_only["annualDividendPerShare"] == 2.0
    assert rate_only["price"] == 50.0
    assert rate_only["payments"] == []

    broken = main.dividend_income_plan({"currency": "USD", "dividendRate": 1.0}, Boom(), as_of="2026-11-29")
    assert broken["annualDividendPerShare"] == 1.0
    assert broken["payments"] == []

    no_dividend = main.dividend_income_plan(
        {"currency": "USD", "currentPrice": 10.0},
        {},
        as_of="2026-11-29",
    )
    assert no_dividend["annualDividendPerShare"] is None
    assert no_dividend["price"] == 10.0
    assert no_dividend["payments"] == []


def test_stale_history_is_not_a_forward_dividend():
    """Old payments are not a forward dividend when Yahoo has no rate.

    MELI's last payments are 0.15 from 2016-2017, and the live rate fields
    are empty, so the estimate must be empty rather than 0.60 a year.
    VZ still pays 0.708 each quarter through October 2026, with rate 2.83.
    """
    as_of = "2026-12-11"
    meli = main.dividend_income_plan(
        {
            "currency": "USD",
            "currentPrice": 1500.0,
            "dividendRate": None,
            "dividendYield": 0,
            "trailingAnnualDividendRate": 0,
        },
        _series([
            (2016, 8, 15, 0.15),
            (2016, 11, 15, 0.15),
            (2017, 2, 15, 0.15),
            (2017, 5, 15, 0.15),
        ]),
        as_of=as_of,
    )
    assert meli["annualDividendPerShare"] is None
    assert meli["frequency"] is None
    assert meli["payments"] == []

    quiet = main.dividend_income_plan(
        {"currency": "USD", "currentPrice": 400.0, "dividendRate": None, "dividendYield": 0},
        {},
        as_of=as_of,
    )
    assert quiet["annualDividendPerShare"] is None
    assert quiet["payments"] == []

    vz_rows = []
    for year in (2025, 2026):
        for month in (1, 4, 7, 10):
            if (year, month) > (2026, 10):
                continue
            vz_rows.append((year, month, 10, 0.708))
    vz = main.dividend_income_plan(
        {
            "currency": "USD",
            "currentPrice": 40.0,
            "dividendRate": 2.83,
            "dividendYield": 6.9,
        },
        _series(vz_rows),
        as_of=as_of,
    )
    assert vz["annualDividendPerShare"] == 2.83
    assert vz["frequency"] == 4
    assert vz["payments"]
    assert all(abs(row["amountPerShare"] - (2.83 / 4)) < 1e-6 for row in vz["payments"])
    assert "2026-10-10" not in {row["exDate"] for row in vz["payments"]}
    assert any(row["exDate"] >= "2027-01-01" for row in vz["payments"])


def test_withholding_net_uses_the_shared_rate():
    """Net income goes through withholding.js, including the 0–50 clamp."""
    script = r"""
const { netOfWithholding } = require("./static/withholding.js");
const {
  holdingIncome,
  portfolioSnapshot,
  parseShares,
  normalizeSymbol,
  holdingsFromLedger,
  fxForCurrency,
  costInBase,
  positionCostInBase,
} = require("./static/portfolio.js");

const out = {
  defaultOn100: netOfWithholding(100, undefined),
  spainOn200: netOfWithholding(200, 19),
  zero: netOfWithholding(100, 0),
  cap: netOfWithholding(100, 60),
  missingGross: netOfWithholding(null, 19),
  junkGross: netOfWithholding("nope", 19),
  holding: holdingIncome({
    annualDividendPerShare: 2.4,
    price: 40,
    currency: "USD",
    payments: [],
  }, 10, 1.5, 19),
  holdingMissingFx: holdingIncome({
    annualDividendPerShare: 2.4,
    price: 40,
    currency: "USD",
    payments: [],
  }, 10, null, 19),
  audHolding: holdingIncome({
    annualDividendPerShare: 2,
    price: 50,
    currency: "AUD",
    payments: [],
  }, 4, null, 19),
};

out.shares = {
  whole: parseShares("10"),
  fraction: parseShares("12.5"),
  commas: parseShares("1,000.25"),
  rounded: parseShares("10.1234567"),
  zero: parseShares("0"),
  negative: parseShares("-2"),
  blank: parseShares("  "),
  junk: parseShares("10 shares"),
  scientific: parseShares("1e2"),
  huge: parseShares("1000000001"),
};
out.symbol = {
  padded: normalizeSymbol(" ko "),
  paris: normalizeSymbol("san.pa"),
  path: normalizeSymbol("../etc"),
  empty: normalizeSymbol(""),
};

// 12 bought and 2 sold is 10 shares. A position sold out entirely is omitted.
const derived = holdingsFromLedger([
  { symbol: "ko", companyName: "Coca-Cola", date: "2024-01-15", shares: 12, amountEUR: 480, pricePerShare: 40 },
  { symbol: "KO", type: "sell", date: "2024-06-01", shares: 2 },
  { symbol: "SAN.PA", companyName: "Sanofi", date: "2024-02-01", shares: 5, amountEUR: 450, pricePerShare: 90 },
  { symbol: "PEP", companyName: "Pepsi", date: "2024-01-01", shares: 8, amountEUR: 800, pricePerShare: 100 },
  { symbol: "PEP", type: "sell", date: "2024-08-01", shares: 8 },
]);
out.derived = derived.map(row => ({ symbol: row.symbol, shares: row.shares, name: row.name }));

const snap = portfolioSnapshot(
  derived,
  {
    KO: { companyName: "Coca-Cola", incomePlan: {
      currency: "USD", price: 40, annualDividendPerShare: 2.4, frequency: 4,
      months: ["2026-11", "2026-12", "2027-01", "2027-02", "2027-03"],
      payments: [
        { exDate: "2026-12-01", payDate: "2026-12-16", month: "2026-12", amountPerShare: 0.6, status: "announced" },
        { exDate: "2027-03-15", payDate: null, month: "2027-03", amountPerShare: 0.6, status: "projected" },
      ],
    }},
  },
  { USD: 1.5 },
  19,
);
out.snapshot = {
  names: snap.rows.map(row => row.name),
  gross: snap.rows.map(row => row.gross),
  totals: snap.totals,
  december: snap.calendar.find(month => month.month === "2026-12"),
  november: snap.calendar.find(month => month.month === "2026-11"),
};

const upsPlan = {
  currency: "USD", price: 100, annualDividendPerShare: 6.56, frequency: 4,
  months: ["2026-11", "2026-12", "2027-01", "2027-02", "2027-03"],
  payments: [
    { exDate: "2026-11-16", payDate: "2026-12-03", month: "2026-12", amountPerShare: 1.64, status: "announced" },
    { exDate: "2027-02-16", payDate: "2027-03-05", month: "2027-03", amountPerShare: 1.64, status: "projected" },
  ],
};
function upsSnap(transactions, shares) {
  return portfolioSnapshot(
    [{ symbol: "UPS", shares, name: "UPS", transactions }],
    { UPS: { companyName: "United Parcel Service", incomePlan: upsPlan } },
    { USD: 1.5 },
    0,
    "2026-11-29",
  );
}
const heldBefore = upsSnap([{ date: "2026-01-10", shares: 1.2 }], 1.2);
const boughtOnEx = upsSnap([{ date: "2026-11-16", shares: 1.2 }], 1.2);
const boughtAfter = upsSnap([
  { date: "2026-01-10", shares: 1.2 },
  { date: "2026-11-20", shares: 5 },
], 6.2);
const soldOnEx = upsSnap([
  { date: "2026-01-10", shares: 1.2 },
  { type: "sell", date: "2026-11-16", shares: 1.2 },
], 0);
out.fx = {
  usdToEur: fxForCurrency("USD", 0.92, "EUR"),
  eurIdentity: fxForCurrency("EUR", null, "EUR"),
  penceToPounds: fxForCurrency("GBp", null, "GBP"),
  audNeedsRate: fxForCurrency("AUD", null, "EUR"),
  audStillOne: fxForCurrency("AUD", null),
  stored: costInBase({ amountEUR: 100, shares: 2, fxRate: 0.9, fxBase: "EUR", currency: "USD" }, 0.5, "EUR"),
  fallback: costInBase({ amountEUR: 100, shares: 2, currency: "USD" }, 0.5, "EUR"),
  oldWithoutCurrency: costInBase({ amountEUR: 80, shares: 2 }, 0.5, "EUR", "USD"),
  position: positionCostInBase(
    [
      { amountEUR: 100, shares: 2, currency: "USD", fxRate: 0.9, fxBase: "EUR" },
      { amountEUR: 40, shares: 1, currency: "USD" },
    ],
    { USD: 0.8 },
    "EUR",
  ),
};
out.pendingCalendar = {
  heldDecember: heldBefore.calendar.find(month => month.month === "2026-12"),
  heldMarch: heldBefore.calendar.find(month => month.month === "2027-03"),
  onExDecember: boughtOnEx.calendar.find(month => month.month === "2026-12"),
  afterDecember: boughtAfter.calendar.find(month => month.month === "2026-12"),
  afterMarch: boughtAfter.calendar.find(month => month.month === "2027-03"),
  soldDecember: soldOnEx.calendar.find(month => month.month === "2026-12"),
};
process.stdout.write(JSON.stringify(out));
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, cwd=ROOT, check=False)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    result = json.loads(proc.stdout)
    assert result["defaultOn100"] == 81
    assert result["spainOn200"] == 162
    assert result["zero"] == 100
    # A typed 60 is kept as 50, so the net is half, not 40.
    assert result["cap"] == 50
    assert result["missingGross"] is None
    assert result["junkGross"] is None

    holding = result["holding"]
    assert holding["gross"] == 24
    assert holding["net"] == 19.44
    assert holding["grossAud"] == 36
    assert abs(holding["netAud"] - 29.16) < 1e-9
    assert holding["value"] == 400
    assert holding["valueAud"] == 600
    assert holding["yieldPct"] == 6

    missing = result["holdingMissingFx"]
    assert missing["gross"] == 24
    assert missing["grossAud"] is None
    assert missing["netAud"] is None
    assert missing["valueAud"] is None
    # Yield does not need a rate. It is income over the price in the same currency.
    assert missing["yieldPct"] == 6

    aud = result["audHolding"]
    assert aud["grossAud"] == 8
    fx = result["fx"]
    assert abs(fx["usdToEur"] - 0.92) < 1e-12
    assert fx["eurIdentity"] == 1
    assert fx["penceToPounds"] == 0.01
    assert fx["audNeedsRate"] is None
    assert fx["audStillOne"] == 1
    # A new buy keeps the rate from the day it was saved. An older buy uses the current rate.
    assert abs(fx["stored"] - 90) < 1e-12
    assert abs(fx["fallback"] - 50) < 1e-12
    assert abs(fx["oldWithoutCurrency"] - 40) < 1e-12
    assert fx["position"]["costKnown"] is True
    assert abs(fx["position"]["remainingCost"] - 122) < 1e-12
    assert aud["valueAud"] == 200
    assert abs(aud["net"] - 6.48) < 1e-9

    shares = result["shares"]
    assert shares["whole"] == 10
    assert shares["fraction"] == 12.5
    assert shares["commas"] == 1000.25
    assert shares["rounded"] == 10.123457
    assert shares["zero"] is None
    assert shares["negative"] is None
    assert shares["blank"] is None
    assert shares["junk"] is None
    assert shares["scientific"] is None
    assert shares["huge"] is None
    assert result["symbol"]["padded"] == "KO"
    assert result["symbol"]["paris"] == "SAN.PA"
    assert result["symbol"]["path"] is None
    assert result["symbol"]["empty"] is None

    # Income and the calendar use shares still held, not the original buy.
    assert result["derived"] == [
        {"symbol": "KO", "shares": 10, "name": "Coca-Cola"},
        {"symbol": "SAN.PA", "shares": 5, "name": "Sanofi"},
    ]

    # SAN.PA has no quote. Its income stays n/a, and the total keeps Coca-Cola's dividend.
    assert result["snapshot"]["names"] == ["Coca-Cola", "Sanofi"]
    gross = result["snapshot"]["gross"]
    assert abs(gross[0] - 24) < 1e-9
    assert gross[1] is None
    assert result["snapshot"]["totals"]["valueAud"] is None
    assert abs(result["snapshot"]["totals"]["grossAud"] - 36) < 1e-9
    assert result["snapshot"]["totals"]["missingDividendCount"] == 1
    assert abs(result["snapshot"]["totals"]["yieldPct"] - 6) < 1e-9
    december = result["snapshot"]["december"]
    # After the pay date the same cash event is marked received.
    assert december["payments"][0]["status"] in ("announced", "received")
    assert december["payments"][0]["gross"] == 6
    assert december["payments"][0]["grossAud"] == 9
    assert abs(december["payments"][0]["netAud"] - 7.29) < 1e-9
    assert result["snapshot"]["november"]["payments"] == []

    # Cash still due after the ex-date stays in the pay month, for shares held before that ex-date.
    pending = result["pendingCalendar"]
    held = pending["heldDecember"]["payments"]
    assert len(held) == 1
    assert held[0]["symbol"] == "UPS"
    assert held[0]["status"] == "announced"
    assert abs(held[0]["gross"] - 1.968) < 1e-9
    assert pending["heldMarch"]["payments"][0]["gross"] == 1.64 * 1.2
    assert pending["onExDecember"]["payments"] == []
    after = pending["afterDecember"]["payments"]
    assert len(after) == 1
    assert abs(after[0]["gross"] - 1.968) < 1e-9
    assert abs(pending["afterMarch"]["payments"][0]["gross"] - 1.64 * 6.2) < 1e-9
    # A sale on the ex-date still qualifies. The position is closed afterwards, so this
    # snapshot is built with the pre-sale shares the caller passed in.
    assert abs(pending["soldDecember"]["payments"][0]["gross"] - 1.968) < 1e-9


def test_partial_income_skips_positions_without_a_dividend():
    """One holding with no forward dividend must not blank the annual total."""
    script = r"""
const { portfolioSnapshot, holdingsSummaryHTML, holdingsTableHTML, calendarHTML, dividendGapNote, withholdingLabel } = require("./static/portfolio.js");
const snap = portfolioSnapshot(
  [
    { symbol: "KO", shares: 10, name: "Coca-Cola" },
    { symbol: "SAN.PA", shares: 5, name: "Sanofi" },
  ],
  {
    KO: { companyName: "Coca-Cola", incomePlan: {
      currency: "USD", price: 40, annualDividendPerShare: 2.4, frequency: 4,
      months: ["2026-12"],
      payments: [
        { exDate: "2026-12-01", payDate: "2026-12-16", month: "2026-12", amountPerShare: 0.6, status: "projected" },
      ],
    }},
    "SAN.PA": { companyName: "Sanofi", incomePlan: {
      currency: "EUR", price: 90, annualDividendPerShare: null, frequency: null,
      months: [], payments: [],
    }},
  },
  { USD: 1.5, EUR: 1.6 },
  0,
  "2026-12-11",
  "EUR",
);
const html = holdingsSummaryHTML(snap);
const table = holdingsTableHTML(snap);
const calendar = calendarHTML(snap);
process.stdout.write(JSON.stringify({
  grossAud: snap.totals.grossAud,
  netAud: snap.totals.netAud,
  grossMonthAud: snap.totals.grossMonthAud,
  missing: snap.totals.missingDividendSymbols,
  note: dividendGapNote(snap.totals.missingDividendSymbols),
  notePlural: dividendGapNote(["MELI", "TSLA"]),
  noteMany: dividendGapNote(["A", "B", "C", "D", "E"]),
  withholding: withholdingLabel(19),
  withholdingHalf: withholdingLabel(19.5),
  tableHasSanofi: table.includes("SAN.PA"),
  tableHasShares: table.includes(">Shares<"),
  tableHasNative: table.includes("money-native"),
  tableHasBase: table.includes("€36.00"),
  htmlHasPartial: html.includes("€36.00"),
  htmlOmitsBlankTotal: !html.includes(">n/a<"),
  htmlWithholding: html.includes("After 0% withholding"),
  calendarHasTicker: calendar.includes("KO"),
  calendarHasMonth: calendar.includes("Dec 2026"),
  calendarHasEstimated: calendar.includes("Est."),
  calendarHasBars: calendar.includes("cal-bars") && calendar.includes(">Dec<"),
  calendarSkipsEmpty: !calendar.includes("No payment"),
  calendarHasShortDate: calendar.includes("Pay 16 Dec"),
  calendarHasNet: calendar.includes("€9.00 net"),
  calendarHasYearTotal: calendar.includes("12-month total") && calendar.lastIndexOf("€9.00 net") > calendar.indexOf("12-month total"),
  december: snap.calendar.find(month => month.month === "2026-12"),
  sortOrder: (() => {
    const ranked = portfolioSnapshot(
      [
        { symbol: "LOW", shares: 1, name: "Low" },
        { symbol: "HIGH", shares: 1, name: "High" },
      ],
      {
        LOW: { companyName: "Low", incomePlan: { currency: "EUR", price: 10, annualDividendPerShare: 1, frequency: 1, months: [], payments: [] } },
        HIGH: { companyName: "High", incomePlan: { currency: "EUR", price: 10, annualDividendPerShare: 4, frequency: 1, months: [], payments: [] } },
      },
      { EUR: 1 },
      0,
      "2026-12-11",
      "EUR",
    );
    const html = holdingsTableHTML(ranked);
    return html.indexOf("HIGH") < html.indexOf("LOW");
  })(),
}));
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, cwd=ROOT, check=False)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    result = json.loads(proc.stdout)
    # 10 shares * 2.40 USD * 1.50 EUR per USD. Sanofi has a price and no dividend.
    assert abs(result["grossAud"] - 36) < 1e-9
    assert abs(result["netAud"] - 36) < 1e-9
    assert abs(result["grossMonthAud"] - 3) < 1e-9
    assert result["missing"] == ["SAN.PA"]
    assert result["note"] == "1 non-dividend holding excluded (SAN.PA)"
    assert result["notePlural"] == "2 non-dividend holdings excluded (MELI, TSLA)"
    assert result["noteMany"] == "5 non-dividend holdings excluded"
    assert result["withholding"] == "After 19% withholding"
    assert result["withholdingHalf"] == "After 19.5% withholding"
    assert result["tableHasSanofi"] is False
    assert result["tableHasShares"] is False
    assert result["tableHasNative"] is False
    assert result["sortOrder"] is True
    assert result["tableHasBase"] is True
    assert result["htmlWithholding"] is True
    assert result["htmlHasPartial"] is True
    assert result["htmlOmitsBlankTotal"] is True
    assert result["calendarHasTicker"] is True
    assert result["calendarHasMonth"] is True
    assert result["calendarHasEstimated"] is True
    assert result["calendarHasBars"] is True
    assert result["calendarSkipsEmpty"] is True
    assert result["calendarHasShortDate"] is True
    assert result["calendarHasNet"] is True
    assert result["calendarHasYearTotal"] is True
    december = result["december"]
    assert december["payments"][0]["symbol"] == "KO"
    assert december["payments"][0]["status"] == "projected"
    assert abs(december["grossAud"] - 9) < 1e-9


def _series(rows):
    import datetime
    divs = {}
    for year, month, day, amount in rows:
        divs[datetime.date(year, month, day)] = amount
    return divs


if __name__ == "__main__":
    test_income_is_forward_dividend_times_shares()
    test_income_rejects_missing_or_unusable_inputs()
    test_yield_is_income_over_market_value()
    test_aud_conversion_uses_the_pair_and_pence()
    test_gbp_dividend_rate_is_scaled_into_pence()
    test_forward_rate_wins_when_it_is_already_in_the_quote_currency()
    test_missing_market_data_does_not_raise()
    test_stale_history_is_not_a_forward_dividend()
    test_withholding_net_uses_the_shared_rate()
    test_partial_income_skips_positions_without_a_dividend()
    print("All portfolio income tests passed.")
