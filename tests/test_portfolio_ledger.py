"""Ledger shares drive income, and the old holdings list is imported once.

Run: python tests/test_portfolio_ledger.py

Current shares are buys minus sells. Estimated income and the 12-month
calendar use that count. A saved My Portfolio list (dlHoldings) is copied
into the purchase ledger when the ledger has no open shares for that
ticker, then the key is removed. A different count keeps the ledger and
records a notice. A missing purchase price leaves P&L as n/a.
"""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run():
    script = r"""
const {
  holdingsFromLedger,
  portfolioSnapshot,
  positionCostBasis,
  positionPnl,
  formatPositionPnl,
  migrateHoldingsIntoLedger,
  readMigrationNotice,
  dismissMigrationNotice,
  readHoldings,
  HOLDINGS_STORAGE_KEY,
  LEDGER_STORAGE_KEY,
  MIGRATION_NOTICE_KEY,
} = require("./static/portfolio.js");

function store(initial) {
  const data = Object.assign({}, initial || {});
  return {
    getItem(key) {
      return Object.prototype.hasOwnProperty.call(data, key) ? data[key] : null;
    },
    setItem(key, value) { data[key] = String(value); },
    removeItem(key) { delete data[key]; },
  };
}

function buy(symbol, shares, extra) {
  return Object.assign({
    id: symbol + "-buy",
    symbol,
    companyName: symbol,
    date: "2024-01-15",
    shares,
    amountEUR: shares * 10,
    pricePerShare: 10,
  }, extra || {});
}

function sell(symbol, shares, date) {
  return { id: symbol + "-sell", type: "sell", symbol, companyName: symbol, date: date || "2024-06-01", shares };
}

const quote = {
  KO: { companyName: "Coca-Cola", incomePlan: {
    currency: "USD", price: 50, annualDividendPerShare: 2.4, frequency: 4,
    months: ["2026-11", "2026-12"],
    payments: [
      { exDate: "2026-12-01", payDate: "2026-12-16", month: "2026-12", amountPerShare: 0.6, status: "announced" },
    ],
  }},
};

const netLedger = [
  buy("KO", 10),
  sell("KO", 4),
  buy("PEP", 8),
  sell("PEP", 8, "2024-08-01"),
];
const derived = holdingsFromLedger(netLedger);
const snap = portfolioSnapshot(derived, quote, { USD: 1.5 }, 19);
const december = snap.calendar.find(month => month.month === "2026-12");

const priced = positionCostBasis([buy("KO", 10, { amountEUR: 400, pricePerShare: 40 }), sell("KO", 4)]);
const unpriced = positionCostBasis([{
  symbol: "PEP", shares: 8, amountEUR: null, pricePerShare: null, date: "2026-11-29", imported: true,
}]);
const mixed = positionCostBasis([
  buy("KO", 10, { amountEUR: 400, pricePerShare: 40 }),
  { symbol: "KO", shares: 5, amountEUR: null, pricePerShare: null, date: "2026-11-29", imported: true },
]);

const today = "2026-11-29";

function migrate(initial) {
  const memory = store(initial);
  const first = migrateHoldingsIntoLedger(memory, { today });
  const afterFirst = memory.getItem(LEDGER_STORAGE_KEY);
  const second = migrateHoldingsIntoLedger(memory, { today });
  return {
    first,
    second,
    ledger: memory.getItem(LEDGER_STORAGE_KEY),
    sameText: memory.getItem(LEDGER_STORAGE_KEY) === afterFirst,
    holdingsKey: memory.getItem(HOLDINGS_STORAGE_KEY),
    notice: readMigrationNotice(memory),
    memory,
  };
}

const fresh = migrate({
  [HOLDINGS_STORAGE_KEY]: JSON.stringify([{ symbol: "pep", shares: "8.5", name: "PepsiCo" }]),
});
const freshRows = JSON.parse(fresh.ledger);

const preserved = '[{"id":"1","symbol":"KO","shares":10,"amountEUR":100.50,"pricePerShare":10.05,"date":"2020-01-02","companyName":"Coca-Cola"}]';
const appended = migrate({
  [LEDGER_STORAGE_KEY]: preserved,
  [HOLDINGS_STORAGE_KEY]: JSON.stringify([
    { symbol: "KO", shares: 10 },
    { symbol: "MSFT", shares: 2, name: "Microsoft" },
  ]),
});
const appendedRows = JSON.parse(appended.ledger);

const conflictRaw = '[{"id":"1","symbol":"KO","shares":10,"amountEUR":100.50,"pricePerShare":10.05,"date":"2020-01-02","companyName":"Coca-Cola"}]';
const conflict = migrate({
  [LEDGER_STORAGE_KEY]: conflictRaw,
  [HOLDINGS_STORAGE_KEY]: JSON.stringify([{ symbol: "KO", shares: 12, name: "Coke" }]),
});
dismissMigrationNotice(conflict.memory);
const noticeAfterDismiss = readMigrationNotice(conflict.memory);
const third = migrateHoldingsIntoLedger(conflict.memory, { today });

const closed = migrate({
  [LEDGER_STORAGE_KEY]: JSON.stringify([buy("KO", 10), sell("KO", 10)]),
  [HOLDINGS_STORAGE_KEY]: JSON.stringify([{ symbol: "KO", shares: 5 }]),
});
const closedRows = JSON.parse(closed.ledger);

const both = migrate({
  [LEDGER_STORAGE_KEY]: preserved,
  [HOLDINGS_STORAGE_KEY]: JSON.stringify([
    { symbol: "KO", shares: 6 },
    { symbol: "PEP", shares: 3 },
  ]),
});

const dust = migrate({
  [LEDGER_STORAGE_KEY]: JSON.stringify([buy("KO", 10.00004, { amountEUR: 100, pricePerShare: 10 })]),
  [HOLDINGS_STORAGE_KEY]: JSON.stringify([{ symbol: "KO", shares: 10 }]),
});

const corruptLedger = '[{"id":1,}';
const corrupt = migrate({
  [LEDGER_STORAGE_KEY]: corruptLedger,
  [HOLDINGS_STORAGE_KEY]: JSON.stringify([{ symbol: "PEP", shares: 4 }]),
});

const corruptHoldings = migrate({
  [LEDGER_STORAGE_KEY]: preserved,
  [HOLDINGS_STORAGE_KEY]: "{",
});

const absent = migrate({ [LEDGER_STORAGE_KEY]: preserved });

process.stdout.write(JSON.stringify({
  derived: derived.map(row => ({ symbol: row.symbol, shares: row.shares })),
  gross: snap.rows.map(row => row.gross),
  decemberGross: december && december.payments[0] ? december.payments[0].gross : null,
  decemberSymbols: december ? december.payments.map(row => row.symbol) : [],
  priced: {
    known: priced.costKnown,
    avg: priced.avgPrice,
    remainingCost: priced.remainingCost,
    pnl: positionPnl(priced.avgPrice, 6, 50),
    text: formatPositionPnl(priced.avgPrice, 6, 50, "USD"),
  },
  unpriced: {
    known: unpriced.costKnown,
    avg: unpriced.avgPrice,
    remainingCost: unpriced.remainingCost,
    pnl: positionPnl(unpriced.avgPrice, unpriced.remainingShares, 100),
    text: formatPositionPnl(unpriced.avgPrice, unpriced.remainingShares, 100, "USD"),
    missingMarket: formatPositionPnl(40, 6, null, "USD"),
  },
  mixedKnown: mixed.costKnown,
  fresh: {
    imported: fresh.first.imported,
    conflicts: fresh.first.conflicts,
    skippedSecond: fresh.second.skipped,
    sameText: fresh.sameText,
    holdingsKey: fresh.holdingsKey,
    notice: fresh.notice,
    row: freshRows[0],
  },
  appended: {
    prefix: appended.ledger.startsWith(preserved.slice(0, -1) + ","),
    first: appendedRows[0],
    added: appendedRows[1],
    conflicts: appended.first.conflicts,
    sameText: appended.sameText,
    holdingsKey: appended.holdingsKey,
    notice: appended.notice,
  },
  conflict: {
    sameRaw: conflict.ledger === conflictRaw,
    conflicts: conflict.first.conflicts,
    notice: conflict.notice,
    imported: conflict.first.imported,
    holdingsKey: conflict.holdingsKey,
    sameText: conflict.sameText,
    noticeAfterDismiss,
    thirdSkipped: third.skipped,
    stillRaw: conflict.memory.getItem(LEDGER_STORAGE_KEY) === conflictRaw,
  },
  closedCount: closedRows.length,
  closedLast: closedRows[closedRows.length - 1],
  closedKept: closedRows.slice(0, 2).map(row => row.id),
  bothPrefix: both.ledger.startsWith(preserved.slice(0, -1) + ","),
  bothConflicts: both.first.conflicts,
  bothImported: both.first.imported,
  bothRows: JSON.parse(both.ledger).length,
  dustConflicts: dust.first.conflicts,
  dustImported: dust.first.imported,
  dustRaw: dust.ledger,
  corruptUntouched: corrupt.ledger === corruptLedger && corrupt.holdingsKey != null && corrupt.first.ok === false,
  corruptHoldingsKey: corruptHoldings.holdingsKey,
  corruptHoldingsLedger: corruptHoldings.ledger,
  absentSkipped: absent.first.skipped,
  absentRaw: absent.ledger,
  unreadableHoldings: readHoldings(store({ [HOLDINGS_STORAGE_KEY]: "{" })).length,
}));
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, cwd=ROOT, check=False)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    return json.loads(proc.stdout)


def test_income_and_calendar_use_net_shares():
    result = _run()
    # 10 bought and 4 sold. The closed PEP position is not income.
    assert result["derived"] == [{"symbol": "KO", "shares": 6}]
    assert abs(result["gross"][0] - 14.4) < 1e-9
    assert abs(result["decemberGross"] - 3.6) < 1e-9
    assert result["decemberSymbols"] == ["KO"]

    priced = result["priced"]
    assert priced["known"] is True
    assert priced["avg"] == 40
    assert priced["remainingCost"] == 240
    assert priced["pnl"] == 60
    assert priced["text"].startswith("+")

    missing = result["unpriced"]
    assert missing["known"] is False
    assert missing["avg"] is None
    assert missing["remainingCost"] is None
    assert missing["pnl"] is None
    assert missing["text"] == "n/a"
    assert missing["missingMarket"] == "n/a"
    # One buy without a price makes the whole cost basis unknown.
    assert result["mixedKnown"] is False


def test_migration_imports_once_and_keeps_conflicts():
    result = _run()

    fresh = result["fresh"]
    assert fresh["imported"] == [{"symbol": "PEP", "shares": 8.5}]
    assert fresh["conflicts"] == []
    assert fresh["holdingsKey"] is None
    assert fresh["notice"] == []
    assert fresh["skippedSecond"] is True
    assert fresh["sameText"] is True
    row = fresh["row"]
    assert row["symbol"] == "PEP"
    assert row["shares"] == 8.5
    assert row["companyName"] == "PepsiCo"
    assert row["date"] == "2026-11-29"
    assert row["amountEUR"] is None
    assert row["pricePerShare"] is None
    assert row["exactSharesProvided"] is True
    assert row["imported"] is True
    assert row.get("type") is None

    added = result["appended"]
    # The original ledger text is still the prefix. Matching KO is not copied.
    assert added["prefix"] is True
    assert added["first"]["id"] == "1"
    assert added["first"]["amountEUR"] == 100.50
    assert added["added"]["symbol"] == "MSFT"
    assert added["added"]["shares"] == 2
    assert added["added"]["pricePerShare"] is None
    assert added["added"]["imported"] is True
    assert added["conflicts"] == []
    assert added["notice"] == []
    assert added["holdingsKey"] is None
    assert added["sameText"] is True

    conflict = result["conflict"]
    assert conflict["sameRaw"] is True
    assert conflict["imported"] == []
    assert conflict["conflicts"] == [{"symbol": "KO", "ledgerShares": 10, "holdingShares": 12}]
    assert conflict["notice"] == [{"symbol": "KO", "ledgerShares": 10, "holdingShares": 12}]
    assert conflict["holdingsKey"] is None
    assert conflict["sameText"] is True
    assert conflict["noticeAfterDismiss"] == []
    assert conflict["thirdSkipped"] is True
    assert conflict["stillRaw"] is True

    # A ticker that was fully sold is not an open holding, so the list is imported.
    assert result["closedCount"] == 3
    assert result["closedKept"] == ["KO-buy", "KO-sell"]
    assert result["closedLast"]["imported"] is True
    assert result["closedLast"]["shares"] == 5
    assert result["closedLast"]["pricePerShare"] is None

    # Different count stays in the ledger. A new ticker is appended after it.
    assert result["bothPrefix"] is True
    assert result["bothConflicts"] == [{"symbol": "KO", "ledgerShares": 10, "holdingShares": 6}]
    assert result["bothImported"] == [{"symbol": "PEP", "shares": 3}]
    assert result["bothRows"] == 2

    # Dust below the open-position threshold is the same holding, not a conflict.
    assert result["dustConflicts"] == []
    assert result["dustImported"] == []
    assert "10.00004" in result["dustRaw"]

    # An unreadable ledger is left byte for byte, and the old key stays.
    assert result["corruptUntouched"] is True
    # An unreadable holdings list removes nothing from the ledger.
    assert result["corruptHoldingsKey"] is None
    assert result["corruptHoldingsLedger"] == (
        '[{"id":"1","symbol":"KO","shares":10,"amountEUR":100.50,'
        '"pricePerShare":10.05,"date":"2020-01-02","companyName":"Coca-Cola"}]'
    )
    assert result["unreadableHoldings"] == 0

    # No old key means the ledger is not rewritten.
    assert result["absentSkipped"] is True
    assert result["absentRaw"].startswith('[{"id":"1"')


if __name__ == "__main__":
    test_income_and_calendar_use_net_shares()
    test_migration_imports_once_and_keeps_conflicts()
    print("All portfolio ledger tests passed.")
