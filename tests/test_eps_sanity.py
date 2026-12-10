"""Yahoo trailing EPS is ignored when net income per share disagrees.

Run: python tests/test_eps_sanity.py

ORA.PA has reported trailingEps 4.07 and trailingPE 3.83. Net income divided
by shares is about 1.50, so the trailing P/E should be about 10.4, nearer
the forward P/E of 14.2 than 3.83.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main

NET_INCOME = 3_974_000_128
SHARES = 2_651_421_454
TRAILING_EPS = 4.07
TRAILING_PE = 3.83
PRICE = TRAILING_PE * TRAILING_EPS


def _ora(**extra):
    info = {
        "currency": "EUR",
        "financialCurrency": "EUR",
        "currentPrice": PRICE,
        "trailingEps": TRAILING_EPS,
        "trailingPE": TRAILING_PE,
        "forwardPE": 14.2,
        "netIncomeToCommon": NET_INCOME,
        "sharesOutstanding": SHARES,
        "dividendRate": 0.75,
        "sector": "Communication Services",
        "industry": "Telecom Services",
    }
    info.update(extra)
    return info


def test_ora_eps_replaces_the_yahoo_trailing_pe():
    eps_calc = NET_INCOME / SHARES
    status, pe = main.current_pe_status(_ora())
    assert status == "adjusted"
    assert abs(eps_calc - 1.50) < 0.01
    assert abs(pe - (PRICE / eps_calc)) < 1e-9
    assert abs(pe - 10.4) < 0.1
    assert pe != TRAILING_PE

    scores = main.score_stock(
        _ora(),
        debt_to_ebitda=2.0,
        settings={"yieldFloor": 4, "growerFloor": 3, "bandPercent": 10, "averageYears": 5, "cutLookbackYears": 5},
        yield_average=4.0,
        pe_average=11.0,
        pe_years_used=5,
        years_raised=5,
        as_of="2026-12-06",
    )
    assert scores["epsStatus"] == "adjusted"
    assert "n/a" not in scores["peLine"].lower()
    assert "10." in scores["peLine"]


def test_close_eps_and_a_different_currency_keep_yahoo():
    eps_calc = NET_INCOME / SHARES
    close = dict(_ora())
    close["trailingEps"] = eps_calc * 1.2
    close["trailingPE"] = PRICE / close["trailingEps"]
    status, pe = main.current_pe_status(close)
    assert status == "ok"
    assert abs(pe - close["trailingPE"]) < 1e-9

    other = _ora(financialCurrency="USD")
    status, pe = main.current_pe_status(other)
    assert status == "ok"
    assert pe == TRAILING_PE


if __name__ == "__main__":
    test_ora_eps_replaces_the_yahoo_trailing_pe()
    test_close_eps_and_a_different_currency_keep_yahoo()
    print("All EPS sanity tests passed.")
