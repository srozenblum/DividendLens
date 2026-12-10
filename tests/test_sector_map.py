"""Watchlist sectors follow Yahoo's industry, then its sector.

Run: python tests/test_sector_map.py

Payments networks are not banks, and restaurants are not Other. A Yahoo
sector is never dropped into Other.
"""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    ("MA", "Financial Services", "Credit Services", "Payments"),
    ("V", "Financial Services", "Credit Services", "Payments"),
    ("MCD", "Consumer Cyclical", "Restaurants", "Restaurants"),
    ("SBUX", "Consumer Cyclical", "Restaurants", "Restaurants"),
    ("JPM", "Financial Services", "Banks - Diversified", "Banks"),
    ("BLK", "Financial Services", "Asset Management", "Asset Management"),
    ("O", "Real Estate", "REIT - Retail", "Real Estate"),
    ("PG", "Consumer Defensive", "Household & Personal Products", "Consumer Staples"),
    ("KO", "Consumer Defensive", "Beverages - Non-Alcoholic", "Food & Beverages"),
    ("JNJ", "Healthcare", "Drug Manufacturers - General", "Pharmaceuticals"),
    ("NEE", "Utilities", "Utilities - Regulated Electric", "Utilities & Electric"),
    ("AWK", "Utilities", "Utilities - Regulated Water", "Water"),
    ("XOM", "Energy", "Oil & Gas Integrated", "Oil & Gas"),
    ("AMT", "Real Estate", "REIT - Specialty", "Real Estate"),
    ("SPG", "Real Estate", "REIT - Mortgage", "Real Estate"),
    ("ASML", "Technology", "Semiconductor Equipment & Materials", "Technology"),
    ("LIN", "Basic Materials", "Specialty Chemicals", "Chemicals"),
    ("NEM", "Basic Materials", "Gold", "Basic Materials"),
    ("CAT", "Industrials", "Farm & Heavy Construction Machinery", "Industrials"),
    ("DIS", "Communication Services", "Entertainment", "Media & Entertainment"),
    ("T", "Communication Services", "Telecom Services", "Telecommunications"),
    ("MAR", "Consumer Cyclical", "Lodging", "Consumer Cyclical"),
    ("GS", "Financial Services", "Capital Markets", "Financial Services"),
    ("", "Financial Services", "", "Financial Services"),
    ("", "", "", "Other"),
]


def _run():
    script = r"""
const fs = require("fs");
const app = fs.readFileSync("./static/app.js", "utf8");
function grab(name) {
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
eval(grab("mapSector(sector, industry, ticker)"));
eval(grab("failsFilterLabel(year)"));
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const mapped = cases.map((row) => mapSector(row[1], row[2], row[0]));
process.stdout.write(JSON.stringify({
  mapped,
  withYear: failsFilterLabel(2020),
  withoutYear: failsFilterLabel(null),
  rowTitle: app.includes('title="${esc(failTip)}"'),
  stockLabel: app.includes("failsFilterLabel(scores.dividendCutYear)"),
  pillReadable: fs.readFileSync("./static/style.css", "utf8").includes("tr.row-fails-filter .rec-pill { color: var(--text); }"),
}));
"""
    proc = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(CASES),
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    return json.loads(proc.stdout)


def test_industries_map_to_a_buy_list_category():
    result = _run()
    assert result["mapped"] == [expected for _ticker, _sector, _industry, expected in CASES]
    assert result["withYear"] == "Cut dividend (2020)"
    assert result["withoutYear"] == "Fails filter"
    assert result["rowTitle"] is True
    assert result["stockLabel"] is True
    assert result["pillReadable"] is True


if __name__ == "__main__":
    test_industries_map_to_a_buy_list_category()
    print(f"All sector map tests passed ({len(CASES)} cases).")
