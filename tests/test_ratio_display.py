"""Which sectors grey out Debt/EBITDA and Price/Book.

Run: python tests/test_ratio_display.py

Banks follow sectorProfile (bank, savings, mortgage, credit). Operating
insurers follow isOperatingInsurer. Insurance brokers keep both ratios.
The score itself is unchanged: a bank Price/Book can still be "buy"
internally, and the stock view mutes the figure instead of treating it as a signal.
"""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    ("bank", "Financial Services", "Banks - Regional", ["debtToEbitda", "priceToBook"]),
    ("savings", "Financial Services", "Savings & Cooperative Banks", ["debtToEbitda", "priceToBook"]),
    ("mortgage", "Financial Services", "Mortgage Finance", ["debtToEbitda", "priceToBook"]),
    ("credit", "Financial Services", "Credit Services", ["debtToEbitda", "priceToBook"]),
    ("insurer", "Financial Services", "Insurance - Diversified", ["debtToEbitda", "priceToBook"]),
    ("life insurer", "Financial Services", "Insurance - Life", ["debtToEbitda", "priceToBook"]),
    ("reinsurance", "Financial Services", "Reinsurance", ["debtToEbitda", "priceToBook"]),
    ("broker", "Financial Services", "Insurance Brokers", []),
    ("telecom", "Communication Services", "Telecom Services", []),
    ("reit", "Real Estate", "REIT - Residential", []),
    ("utility", "Utilities", "Utilities - Regulated Electric", []),
    ("holding", "Financial Services", "Conglomerates", []),
]


def _excluded():
    script = r"""
const fs = require("fs");
const { ratiosExcludedFromScore, scoreMetrics } = require("./static/scoring.js");
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const excluded = cases.map((c) => ratiosExcludedFromScore(c.sector, c.industry));
const bankBook = scoreMetrics({
  sector: "Financial Services",
  industry: "Banks - Regional",
  per: 8,
  dividendYield: 5,
  debtToEbitda: 1.2,
  priceToBook: 0.8,
  payoutRatio: 40,
  minYield: 4,
  maxPer: 15,
});
const app = fs.readFileSync("./static/app.js", "utf8");
process.stdout.write(JSON.stringify({
  excluded,
  bankBook: bankBook.bookScore,
  bankDebt: bankBook.debtScore,
  bankProfile: bankBook.sectorProfile,
  watchlistCallsHelper: app.includes("function ratioCellHTML") && app.includes("ratiosExcludedFromScore"),
  analysisGreys: app.includes("kv-unused") && app.includes("ratiosExcludedFromScore"),
}));
"""
    proc = subprocess.run(
        ["node", "-e", script],
        input=json.dumps([
            {"sector": sector, "industry": industry} for _, sector, industry, _expected in CASES
        ]),
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    return json.loads(proc.stdout)


def test_sector_hiding():
    result = _excluded()
    assert result["excluded"] == [expected for _name, _sector, _industry, expected in CASES]
    # Muting the row does not retune the bank book or debt score.
    assert result["bankProfile"] == "bank"
    assert result["bankBook"] == "buy"
    assert result["bankDebt"] == "safe"
    assert result["watchlistCallsHelper"] is True
    assert result["analysisGreys"] is True


if __name__ == "__main__":
    test_sector_hiding()
    print(f"All ratio display tests passed ({len(CASES)} sectors).")
