"""Recommendation history: refresh changes only, no slider entries, dedupe, cap.

Run: python tests/test_rec_history.py

The rules live in static/recHistory.js. This file loads that module in Node
and checks the cases the watchlist depends on. pytest is not required.
"""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_js():
    script = r"""
const fs = require("fs");
const hist = require("./static/recHistory.js");
const { recommendationForItem } = require("./static/scoring.js");
const app = fs.readFileSync("./static/app.js", "utf8");

function body(name) {
  const lines = app.split(/\r?\n/);
  const start = lines.findIndex((line) => line.startsWith("function " + name));
  if (start < 0) throw new Error("missing " + name);
  const out = [lines[start]];
  for (let i = start + 1; i < lines.length; i++) {
    if (lines[i].startsWith("function ") || lines[i].startsWith("async function ")) break;
    out.push(lines[i]);
  }
  return out.join("\n");
}

const row = {
  symbol: "T",
  hasScoreInputs: true,
  sector: "Communication Services",
  industry: "Telecom Services",
  per: 12.4,
  divYield: 4.78,
  debtToEbitda: 2.1,
  priceToBook: 1.47,
  payoutRatio: 50,
  recommendation: "strong_buy",
  yieldAverage: 3,
  peAverage: 20,
  peYearsUsed: 4,
  yearsDividendRaised: 10,
  epsStatus: "ok",
  asOf: "2026-11-29",
};

const raised = Object.assign({}, row, { divYield: 6.5 });
const atFour = recommendationForItem(row, 4, 15);
const atFive = recommendationForItem(row, 5, 15);
const raisedAtFive = recommendationForItem(raised, 5, 15);

const unchangedRefresh = hist.recordRefreshedRecommendation({}, {
  source: "refresh",
  previousItem: row,
  nextItem: Object.assign({}, row),
  minYield: 5,
  maxPer: 15,
  date: "2026-11-29",
  scorer: recommendationForItem,
});

const realChange = hist.recordRefreshedRecommendation({}, {
  source: "refresh",
  previousItem: row,
  nextItem: raised,
  minYield: 5,
  maxPer: 15,
  date: "2026-11-29",
  scorer: recommendationForItem,
});

const slider = hist.applyRecommendationHistory({}, {
  symbol: "T",
  source: "slider",
  previousLabel: "buy",
  nextLabel: "strong_buy",
  date: "2026-11-29",
  metrics: { forwardYield: 6.5, per: 12.4, minYield: 5, maxPer: 15 },
});

const sameLabel = hist.applyRecommendationHistory({}, {
  symbol: "T",
  source: "refresh",
  previousLabel: "buy",
  nextLabel: "buy",
  date: "2026-11-29",
});

const noPrior = hist.applyRecommendationHistory({}, {
  symbol: "T",
  source: "refresh",
  previousLabel: "",
  nextLabel: "buy",
  date: "2026-11-29",
});

let history = realChange.history;
const duplicate = hist.applyRecommendationHistory(history, {
  symbol: "t",
  source: "refresh",
  previousLabel: "buy",
  nextLabel: "strong_buy",
  date: "2026-11-29",
  metrics: { forwardYield: 6.5, per: 12.4, minYield: 5, maxPer: 15 },
});
const laterSameDay = hist.applyRecommendationHistory(history, {
  symbol: "T",
  source: "refresh",
  previousLabel: "strong_buy",
  nextLabel: "neutral",
  date: "2026-11-29",
  metrics: { forwardYield: 3, per: 12.4, minYield: 5, maxPer: 15 },
});
const nextDay = hist.applyRecommendationHistory(history, {
  symbol: "T",
  source: "refresh",
  previousLabel: "buy",
  nextLabel: "strong_buy",
  date: "2026-11-30",
  metrics: { forwardYield: 6.5, per: 12.4, minYield: 5, maxPer: 15 },
});

let capped = {};
for (let day = 1; day <= 25; day++) {
  const date = "2026-01-" + String(day).padStart(2, "0");
  const step = hist.applyRecommendationHistory(capped, {
    symbol: "SAN.MC",
    source: "refresh",
    previousLabel: "neutral",
    nextLabel: "buy",
    date,
    metrics: { forwardYield: 4, per: 10, minYield: 4, maxPer: 15, dividendCut: false },
  });
  capped = step.history;
}

const pruned = hist.pruneRecommendationHistory({
  T: [{ date: "2026-11-29", from: "buy", to: "strong_buy", metrics: {} }],
  "SAN.MC": [{ date: "2026-11-29", from: "neutral", to: "buy", metrics: {} }],
  GONE: [{ date: "2026-11-29", from: "buy", to: "neutral", metrics: {} }],
}, ["t", "SAN.MC"]);

const forgotten = hist.forgetRecommendationHistory(pruned, "SAN.MC");
const dirty = hist.applyRecommendationHistory({}, {
  symbol: " CS.PA ",
  source: "refresh",
  previousLabel: "neutral",
  nextLabel: "buy",
  date: "2026-11-29",
  metrics: { forwardYield: "5.06", per: "nope", minYield: 4, maxPer: 15, dividendCut: "yes", extra: 1 },
});

const latest = hist.latestRecommendationChange({
  T: [
    { date: "2026-11-26", from: "buy", to: "strong_buy", metrics: {} },
    { date: "2026-11-20", from: "neutral", to: "buy", metrics: {} },
  ],
}, "T");

const phrase = hist.formatRecommendationChange(
  { date: "2026-11-26", from: "buy", to: "strong_buy" },
  "2026-11-29",
);

const peLine = hist.labelChangeLine({
  date: "2026-12-06",
  from: "neutral",
  to: "buy",
  previousMetrics: {
    forwardYield: 4.28, per: 18, yieldFloor: 4, dividendCut: false,
    peState: "near", yieldState: "near",
  },
  metrics: {
    forwardYield: 4.28, per: 17.4, yieldFloor: 4, dividendCut: false,
    peState: "better", yieldState: "near",
  },
}, "2026-12-06");

const floorLine = hist.labelChangeLine({
  date: "2026-12-03",
  from: "buy",
  to: "neutral",
  previousMetrics: {
    forwardYield: 4.2, per: 17.4, yieldFloor: 4, dividendCut: false,
    peState: "near", yieldState: "near",
  },
  metrics: {
    forwardYield: 3.8, per: 17.4, yieldFloor: 4, dividendCut: false,
    peState: "near", yieldState: "worse",
  },
}, "2026-12-06");

const criteriaLine = hist.labelChangeLine({
  date: "2026-12-06",
  from: "buy",
  to: "neutral",
  previousMetrics: {
    forwardYield: 4.28, per: 17.4, dividendCut: false, yieldFloor: 4,
    averageYears: 5, yieldState: "near", peState: "near",
  },
  metrics: {
    forwardYield: 4.28, per: 17.4, dividendCut: false, yieldFloor: 4,
    averageYears: 10, yieldState: "near", peState: "near",
  },
}, "2026-12-06");

const oldLine = hist.labelChangeLine({
  date: "2026-12-06",
  from: "neutral",
  to: "buy",
  metrics: { forwardYield: 4.28, per: 17.4 },
}, "2026-12-06");

const cutLine = hist.labelChangeLine({
  date: "2026-12-06",
  from: "buy",
  to: "fails_filter",
  previousMetrics: { forwardYield: 5, per: 12, yieldFloor: 4, dividendCut: false },
  metrics: { forwardYield: 5, per: 12, yieldFloor: 4, dividendCut: true },
}, "2026-12-06");

const storedStates = hist.recommendationKeyMetrics({
  forwardYield: 4.28, per: 17.4, yieldState: "better", peState: "worse",
  yieldShort: false, peShort: true, averageYears: 10,
});

const countsFn = body("recommendationCountsHTML(items)");
const changeFn = body("recommendationChangeHTML(symbol)");
const detailsFn = body("watchlistDetailsHTML(item, scored)");
const stockDetails = body("analysisDetailsHTML(data, scores)");
const kvRow = body("analysisKvRow(label, value, tooltip, status, unused)");

const thresholds = body("onThresholdsChanged()");
const refresh = body("applyWatchlistRefresh(symbol, data)");
const table = body("renderWatchlistTable()");
const analysis = body("renderResults(data)");

process.stdout.write(JSON.stringify({
  atFour,
  atFive,
  raisedAtFive,
  unchanged: unchangedRefresh.reason,
  unchangedCount: Object.keys(unchangedRefresh.history).length,
  realReason: realChange.reason,
  realEntry: (realChange.history.T || [])[0] || null,
  slider: slider.reason,
  sliderCount: Object.keys(slider.history).length,
  sameLabel: sameLabel.reason,
  noPrior: noPrior.reason,
  duplicate: duplicate.reason,
  duplicateCount: (duplicate.history.T || []).length,
  laterCount: (laterSameDay.history.T || []).length,
  laterTo: (laterSameDay.history.T || []).map((e) => e.to),
  nextDayCount: (nextDay.history.T || []).length,
  capLength: (capped["SAN.MC"] || []).length,
  capFirst: ((capped["SAN.MC"] || [])[0] || {}).date || null,
  capLast: ((capped["SAN.MC"] || []).slice(-1)[0] || {}).date || null,
  prunedKeys: Object.keys(pruned).sort(),
  forgottenKeys: Object.keys(forgotten).sort(),
  cleared: hist.clearRecommendationHistory(),
  dirtyKey: Object.keys(dirty.history),
  dirtyMetrics: ((dirty.history["CS.PA"] || [])[0] || {}).metrics || null,
  phrase,
  peLine,
  floorLine,
  criteriaLine,
  oldLine,
  cutLine,
  storedYieldState: storedStates.yieldState || null,
  storedPeState: storedStates.peState || null,
  storedPeShort: storedStates.peShort === true,
  storedYears: storedStates.averageYears,
  countsFilter: countsFn.includes("setWatchlistRecFilter"),
  countsSkipZero: countsFn.includes("if (!counts[key]) continue"),
  changeUsesLine: changeFn.includes("labelChangeLine"),
  changeDropsPopup: !changeFn.includes("rec-history-pop"),
  detailsHasCagr: detailsFn.includes("5y CAGR"),
  detailsHasMedian: detailsFn.includes("P/E vs ") && detailsFn.includes("y median"),
  detailsHasTrailing: detailsFn.includes("Trailing 12M yield"),
  tableHasSummary: table.includes("recommendationCountsHTML"),
  tableHasDetailRow: table.includes("wl-detail-row"),
  latestOutOfOrder: latest && latest.date,
  today: hist.historyAgeText("2026-11-29", "2026-11-29"),
  yesterday: hist.historyAgeText("2026-11-28", "2026-11-29"),
  thresholdsRecords: thresholds.includes("recordRefreshedRecommendation"),
  refreshRecords: refresh.includes("recordRefreshedRecommendation"),
  refreshSource: refresh.includes('source: "refresh"') || refresh.includes("source: 'refresh'"),
  tableHasTrailingHeader: table.includes("Trailing 12M Yield"),
  tableHasForward: table.includes(">Yield ") && table.includes("metricWithDotHTML"),
  tableHasVsColumns: table.includes("Yield vs avg") || table.includes("P/E vs avg"),
  tableHasPe: table.includes(">P/E "),
  tableHasDetails: table.includes("watchlistDetailsHTML"),
  tableHasRatioHelper: table.includes("ratioCellHTML"),
  analysisHasTrailing: stockDetails.includes("Trailing 12M yield"),
  analysisGreys: stockDetails.includes("ratiosExcludedFromScore") && kvRow.includes("kv-unused"),
  analysisHasSections: stockDetails.includes(">Valuation<") && stockDetails.includes(">Dividend<"),
  analysisKeepsDots: stockDetails.includes("comparisonLineHTML"),
  analysisDropsForwardCard: !stockDetails.includes("Forward Yield"),
  analysisDropsThreeYear: !stockDetails.includes("3yr") && !stockDetails.includes("historical-yield-context"),
  analysisDropsBanner: !stockDetails.includes("sector-note-banner") && !stockDetails.includes("sustain-warn-line"),
  tableDropsAnalyze: !table.includes("table-btn-analyze"),
  tableBuys: table.includes(">Buy<") && table.includes("openPurchaseFromList"),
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


def test_history_rules():
    result = _run_js()
    # 4.78% is a strong buy at a 4% floor and only a buy once the floor is 5%.
    assert result["atFour"] == "strong_buy"
    assert result["atFive"] == "buy"
    assert result["raisedAtFive"] == "strong_buy"

    # Refreshing the same figures at the new floor does not invent a change.
    # The stored snapshot still says strong_buy; the row on screen already says buy.
    assert result["unchanged"] == "unchanged"
    assert result["unchangedCount"] == 0

    assert result["realReason"] == "recorded"
    entry = result["realEntry"]
    assert entry["date"] == "2026-11-29"
    assert entry["from"] == "buy"
    assert entry["to"] == "strong_buy"
    assert entry["metrics"]["forwardYield"] == 6.5
    assert entry["metrics"]["per"] == 12.4
    assert entry["metrics"]["minYield"] == 5
    assert entry["metrics"]["yieldFloor"] == 5
    assert "maxPer" not in entry["metrics"]

    assert result["slider"] == "not_refresh"
    assert result["sliderCount"] == 0
    assert result["sameLabel"] == "unchanged"
    assert result["noPrior"] == "no_label"

    assert result["duplicate"] == "duplicate"
    assert result["duplicateCount"] == 1
    assert result["laterCount"] == 2
    assert result["laterTo"] == ["strong_buy", "neutral"]
    assert result["nextDayCount"] == 2

    assert result["capLength"] == 20
    assert result["capFirst"] == "2026-01-06"
    assert result["capLast"] == "2026-01-25"

    assert result["prunedKeys"] == ["SAN.MC", "T"]
    assert result["forgottenKeys"] == ["T"]
    assert result["cleared"] == {}

    assert result["dirtyKey"] == ["CS.PA"]
    metrics = result["dirtyMetrics"]
    assert metrics["forwardYield"] == 5.06
    assert metrics["per"] is None
    assert metrics["minYield"] == 4
    assert metrics["dividendCut"] is False
    assert "extra" not in metrics

    assert result["phrase"] == "Buy -> Strong Buy, 3 days ago"
    assert result["peLine"] == "From Neutral today: P/E now below its median"
    assert result["floorLine"] == "From Buy on 3 Dec: yield fell below 4%"
    assert result["criteriaLine"] == "From Buy today: criteria changed"
    assert result["oldLine"] == "From Neutral today"
    assert result["cutLine"] == "From Buy today: it cut its dividend"
    assert result["storedYieldState"] == "better"
    assert result["storedPeState"] == "worse"
    assert result["storedPeShort"] is True
    assert result["storedYears"] == 10
    assert result["countsFilter"] is True
    assert result["countsSkipZero"] is True
    assert result["changeUsesLine"] is True
    assert result["changeDropsPopup"] is True
    assert result["detailsHasCagr"] is True
    assert result["detailsHasMedian"] is True
    assert result["detailsHasTrailing"] is True
    assert result["tableHasSummary"] is True
    assert result["tableHasDetailRow"] is True
    assert result["latestOutOfOrder"] == "2026-11-26"
    assert result["today"] == "today"
    assert result["yesterday"] == "1 day ago"

    assert result["thresholdsRecords"] is False
    assert result["refreshRecords"] is True
    assert result["refreshSource"] is True
    assert result["tableHasTrailingHeader"] is False
    assert result["tableHasForward"] is True
    assert result["tableHasVsColumns"] is False
    assert result["tableHasPe"] is True
    assert result["tableHasDetails"] is True
    # Debt and book value left the table. They stay in the details text.
    assert result["tableHasRatioHelper"] is False
    assert result["analysisHasTrailing"] is True
    assert result["analysisGreys"] is True
    assert result["analysisHasSections"] is True
    assert result["analysisKeepsDots"] is True
    assert result["analysisDropsForwardCard"] is True
    assert result["analysisDropsThreeYear"] is True
    assert result["analysisDropsBanner"] is True
    assert result["tableDropsAnalyze"] is True
    assert result["tableBuys"] is True


if __name__ == "__main__":
    test_history_rules()
    print("All recommendation history tests passed.")
