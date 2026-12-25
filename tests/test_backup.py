"""Backup file shape and the keys it is allowed to restore.

Run: python tests/test_backup.py
"""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _node(script):
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, cwd=ROOT, check=False)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr or proc.stdout)
    return json.loads(proc.stdout)


def test_backup_round_trip_keeps_stored_strings():
    result = _node(r"""
const { buildBackup, parseBackup, applyBackup, BACKUP_KEYS } = require("./static/backup.js");
const store = {
  data: { wl: '["KO"]', dlBaseCurrency: "EUR", dlTheme: "light" },
  getItem(key) { return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : null; },
  setItem(key, value) { this.data[key] = String(value); },
  removeItem(key) { delete this.data[key]; },
};
const backup = buildBackup(store, "2026-12-25");
const parsed = parseBackup(JSON.stringify(backup));
const target = {
  data: { wl: '["OLD"]', portfolio: "[]", dlTheme: "dark", leftover: "no" },
  getItem(key) { return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : null; },
  setItem(key, value) { this.data[key] = String(value); },
  removeItem(key) { delete this.data[key]; },
};
applyBackup(target, parsed.data);
process.stdout.write(JSON.stringify({
  app: backup.app,
  version: backup.version,
  exportedAt: backup.exportedAt,
  keys: BACKUP_KEYS,
  ok: parsed.ok,
  wl: target.data.wl,
  theme: target.data.dlTheme,
  currency: target.data.dlBaseCurrency,
  portfolioGone: target.data.portfolio === undefined,
  leftover: target.data.leftover,
}));
""")
    assert result["app"] == "DividendLens"
    assert result["version"] == 1
    assert result["exportedAt"] == "2026-12-25"
    assert "wl" in result["keys"]
    assert "portfolio" in result["keys"]
    assert "dlRecHistory" in result["keys"]
    assert "dlWithholdingTax" in result["keys"]
    assert result["ok"] is True
    assert result["wl"] == '["KO"]'
    assert result["theme"] == "light"
    assert result["currency"] == "EUR"
    # The backup had no portfolio key, so the replace removes the old one.
    assert result["portfolioGone"] is True
    # A key the app does not own is left alone.
    assert result["leftover"] == "no"


def test_invalid_backup_is_rejected_before_any_restore():
    result = _node(r"""
const { parseBackup } = require("./static/backup.js");
const cases = {
  junk: parseBackup("{"),
  array: parseBackup("[]"),
  otherApp: parseBackup(JSON.stringify({ app: "Other", version: 1, data: {} })),
  badVersion: parseBackup(JSON.stringify({ app: "DividendLens", version: 2, data: {} })),
  noData: parseBackup(JSON.stringify({ app: "DividendLens", version: 1 })),
  unknown: parseBackup(JSON.stringify({ app: "DividendLens", version: 1, data: { secret: "x" } })),
  notText: parseBackup(JSON.stringify({ app: "DividendLens", version: 1, data: { wl: ["KO"] } })),
  empty: parseBackup(JSON.stringify({ app: "DividendLens", version: 1, exportedAt: "2026-12-25", data: {} })),
};
process.stdout.write(JSON.stringify(cases));
""")
    assert result["junk"]["ok"] is False
    assert result["array"]["ok"] is False
    assert result["otherApp"]["ok"] is False
    assert result["badVersion"]["ok"] is False
    assert result["noData"]["ok"] is False
    assert result["unknown"]["ok"] is False
    assert result["notText"]["ok"] is False
    assert result["empty"]["ok"] is True


if __name__ == "__main__":
    test_backup_round_trip_keeps_stored_strings()
    test_invalid_backup_is_rejected_before_any_restore()
    print("All backup tests passed.")
