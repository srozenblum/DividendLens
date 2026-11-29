"""Dividend calendar for the next 12 months, from the payment cycle.

Run: python tests/test_portfolio_calendar.py

Monthly, quarterly, semiannual and annual payers each keep their own
cadence. A published ex-date is announced. Later dates are projected.
A special squeezed against a regular date does not change the frequency.
Missing history does not raise.
"""
import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main

AS_OF = datetime.date(2026, 11, 29)


def _series(rows):
    divs = {}
    for year, month, day, amount in rows:
        divs[datetime.date(year, month, day)] = amount
    return divs


def _quarters(years, amount=0.50, day=15):
    rows = []
    for year in years:
        for month in (3, 6, 9, 12):
            rows.append((year, month, day, amount))
    return rows


def _by_ex(plan):
    return {row["exDate"]: row for row in plan["payments"]}


def test_window_is_twelve_months_from_the_as_of_month():
    months = main.calendar_months(AS_OF, 12)
    assert months[0] == "2026-11"
    assert months[-1] == "2027-10"
    assert len(months) == 12
    assert len(set(months)) == 12


def test_quarterly_payer_projects_four_dates_and_marks_the_declared_one():
    rows = _quarters(range(2023, 2026), 0.50)
    rows += [(2026, 3, 15, 0.53), (2026, 6, 15, 0.53), (2026, 9, 15, 0.53)]
    # A supplemental two weeks after the March payment must not look monthly.
    rows.append((2026, 3, 28, 0.20))
    info = {
        "currency": "USD",
        "currentPrice": 40.0,
        "dividendRate": 2.12,
        "dividendYield": 5.3,
        "exDividendDate": "2026-12-01",
        "dividendDate": "2026-12-16",
    }
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    assert plan["frequency"] == 4
    assert plan["annualDividendPerShare"] == 2.12
    found = _by_ex(plan)
    assert set(found) == {"2026-12-01", "2027-03-15", "2027-06-15", "2027-09-15"}
    announced = found["2026-12-01"]
    assert announced["status"] == "announced"
    assert announced["payDate"] == "2026-12-16"
    assert announced["month"] == "2026-12"
    assert abs(announced["amountPerShare"] - 0.53) < 1e-6
    for ex_date in ("2027-03-15", "2027-06-15", "2027-09-15"):
        row = found[ex_date]
        assert row["status"] == "projected"
        assert abs(row["amountPerShare"] - 0.53) < 1e-6
        # The declared pair is 15 days apart, so later pay dates follow that gap.
        paid = datetime.date.fromisoformat(row["payDate"])
        ex = datetime.date.fromisoformat(ex_date)
        assert (paid - ex).days == 15
    # December 2027 is outside the twelve months that start in November 2026.
    assert "2027-12-15" not in found


def test_monthly_payer_fills_the_months_still_ahead():
    rows = []
    for year in (2025, 2026):
        for month in range(1, 13):
            if year == 2026 and month > 11:
                continue
            rows.append((year, month, 15, 0.10))
    info = {"currency": "USD", "currentPrice": 20.0, "dividendRate": 1.20, "dividendYield": 6.0}
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    assert plan["frequency"] == 12
    assert plan["annualDividendPerShare"] == 1.20
    # November 15 has already passed. December through October remain.
    assert [row["exDate"] for row in plan["payments"]] == [
        "2026-12-15",
        "2027-01-15",
        "2027-02-15",
        "2027-03-15",
        "2027-04-15",
        "2027-05-15",
        "2027-06-15",
        "2027-07-15",
        "2027-08-15",
        "2027-09-15",
        "2027-10-15",
    ]
    assert all(row["status"] == "projected" for row in plan["payments"])
    assert all(abs(row["amountPerShare"] - 0.10) < 1e-6 for row in plan["payments"])
    assert all(row["payDate"] is None for row in plan["payments"])


def test_monthly_includes_the_current_month_when_it_has_not_gone_ex():
    rows = []
    for year in (2025, 2026):
        for month in range(1, 13):
            if year == 2026 and month > 10:
                continue
            rows.append((year, month, 15, 0.10))
    info = {"currency": "USD", "dividendRate": 1.20}
    plan = main.dividend_income_plan(info, _series(rows), as_of="2026-11-01")
    dates = [row["exDate"] for row in plan["payments"]]
    assert dates[0] == "2026-11-15"
    assert dates[-1] == "2027-10-15"
    assert len(dates) == 12


def test_semiannual_keeps_the_interim_and_the_final():
    rows = []
    for year in (2024, 2025, 2026):
        rows.append((year, 3, 5, 1.00))
        rows.append((year, 9, 3, 1.40))
    info = {"currency": "AUD", "currentPrice": 55.0, "dividendRate": 2.40, "dividendYield": 4.36}
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    assert plan["frequency"] == 2
    assert plan["annualDividendPerShare"] == 2.40
    found = _by_ex(plan)
    assert set(found) == {"2027-03-05", "2027-09-03"}
    assert abs(found["2027-03-05"]["amountPerShare"] - 1.00) < 1e-6
    assert abs(found["2027-09-03"]["amountPerShare"] - 1.40) < 1e-6
    assert all(row["status"] == "projected" for row in plan["payments"])
    # Ten shares, already in AUD, so the rate is 1 and no pair is required.
    gross = main.scale_by_shares(plan["annualDividendPerShare"], 10)
    assert main.convert_money(gross, main.quote_to_aud_rate("AUD", {})) == 24.0


def test_annual_payer_projects_the_same_day_next_year():
    rows = [(year, 5, 5, 4.12) for year in (2023, 2024, 2025, 2026)]
    info = {"currency": "EUR", "currentPrice": 90.0, "dividendRate": 4.12, "dividendYield": 4.58}
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    assert plan["frequency"] == 1
    assert plan["annualDividendPerShare"] == 4.12
    assert len(plan["payments"]) == 1
    only = plan["payments"][0]
    assert only["exDate"] == "2027-05-05"
    assert only["month"] == "2027-05"
    assert only["status"] == "projected"
    assert abs(only["amountPerShare"] - 4.12) < 1e-6


def test_a_stale_cycle_is_not_extended_without_an_announcement():
    rows = [(year, 5, 5, 1.0) for year in (2018, 2019, 2020)]
    info = {"currency": "USD", "currentPrice": 10.0, "dividendRate": 1.0}
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    assert plan["annualDividendPerShare"] == 1.0
    assert plan["payments"] == []


def test_announced_date_is_kept_when_the_cycle_has_gone_quiet():
    rows = [(year, 5, 5, 1.0) for year in (2018, 2019, 2020)]
    info = {
        "currency": "USD",
        "dividendRate": 1.0,
        "exDividendDate": "2026-12-15",
        "dividendDate": "2027-01-05",
    }
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    assert len(plan["payments"]) == 1
    only = plan["payments"][0]
    assert only["status"] == "announced"
    assert only["exDate"] == "2026-12-15"
    assert only["payDate"] == "2027-01-05"
    # Cash lands in January, so the month follows the pay date.
    assert only["month"] == "2027-01"


def test_unix_ex_date_is_read_as_a_utc_calendar_day():
    rows = _quarters(range(2024, 2026), 0.50)
    rows += [(2026, 3, 15, 0.50), (2026, 6, 15, 0.50), (2026, 9, 15, 0.50)]
    stamp = int(datetime.datetime(2026, 12, 15, tzinfo=datetime.timezone.utc).timestamp())
    info = {"currency": "USD", "dividendRate": 2.0, "exDividendDate": stamp}
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    found = _by_ex(plan)
    assert found["2026-12-15"]["status"] == "announced"
    assert found["2026-12-15"]["payDate"] is None


def test_one_payment_and_a_matching_rate_sets_the_frequency():
    info = {"currency": "USD", "dividendRate": 2.0, "currentPrice": 40.0}
    plan = main.dividend_income_plan(info, _series([(2026, 9, 15, 0.50)]), as_of=AS_OF)
    assert plan["frequency"] == 4
    assert plan["annualDividendPerShare"] == 2.0
    dates = [row["exDate"] for row in plan["payments"]]
    assert dates[0] == "2026-12-15"
    assert all(abs(row["amountPerShare"] - 0.50) < 1e-6 for row in plan["payments"])


def test_calendar_month_end_does_not_drift():
    rows = []
    for year in (2025, 2026):
        for month in range(1, 13):
            if year == 2026 and month > 3:
                continue
            day = 31 if month in (1, 3) else 28
            rows.append((year, month, day, 0.10))
    info = {"currency": "USD", "dividendRate": 1.20}
    plan = main.dividend_income_plan(info, _series(rows), as_of="2026-03-31")
    by_month = {row["exDate"][5:7]: row["exDate"] for row in plan["payments"]}
    # January keeps the 31st. It does not stay on the 28th after February.
    assert by_month["01"] == "2027-01-31"


def test_passed_ex_date_stays_on_the_calendar_until_the_pay_date():
    """UPS: ex-date 16 Nov 2026, payable 3 Dec 2026. On 29 Nov the cash is still ahead."""
    rows = []
    for year in (2024, 2025, 2026):
        for month in (2, 5, 8, 11):
            amount = 1.64 if (year, month) == (2026, 11) else 1.63
            rows.append((year, month, 16, amount))
    info = {
        "currency": "USD",
        "currentPrice": 100.0,
        "dividendRate": 6.56,
        "exDividendDate": "2026-11-16",
        "dividendDate": "2026-12-03",
    }
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    found = _by_ex(plan)
    pending = found["2026-11-16"]
    assert pending["status"] == "announced"
    assert pending["payDate"] == "2026-12-03"
    assert pending["month"] == "2026-12"
    assert abs(pending["amountPerShare"] - 1.64) < 1e-6
    # The next quarter is still its own date. The unpaid dividend did not replace it.
    assert found["2027-02-16"]["status"] == "projected"
    assert found["2027-02-16"]["exDate"] == "2027-02-16"

    on_pay_day = _by_ex(main.dividend_income_plan(info, _series(rows), as_of="2026-12-03"))
    assert on_pay_day["2026-11-16"]["payDate"] == "2026-12-03"
    after_pay_day = _by_ex(main.dividend_income_plan(info, _series(rows), as_of="2026-12-04"))
    assert "2026-11-16" not in after_pay_day


def test_unpaid_monthly_dividend_does_not_replace_the_next_ex_date():
    rows = []
    for year in (2025, 2026):
        for month in range(1, 13):
            if year == 2026 and month > 11:
                continue
            rows.append((year, month, 15, 0.10))
    info = {
        "currency": "USD",
        "dividendRate": 1.20,
        "exDividendDate": "2026-11-15",
        "dividendDate": "2026-12-02",
    }
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    found = _by_ex(plan)
    assert found["2026-11-15"]["status"] == "announced"
    assert found["2026-11-15"]["payDate"] == "2026-12-02"
    assert found["2026-11-15"]["month"] == "2026-12"
    assert abs(found["2026-11-15"]["amountPerShare"] - 0.10) < 1e-6
    assert found["2026-12-15"]["status"] == "projected"
    assert found["2026-12-15"]["exDate"] == "2026-12-15"


def test_a_pay_date_already_passed_does_not_return_to_the_calendar():
    rows = []
    for year in (2024, 2025, 2026):
        for month in (2, 5, 8, 11):
            rows.append((year, month, 16, 1.63))
    info = {
        "currency": "USD",
        "dividendRate": 6.52,
        "exDividendDate": "2026-11-16",
        "dividendDate": "2026-11-20",
    }
    plan = main.dividend_income_plan(info, _series(rows), as_of=AS_OF)
    assert "2026-11-16" not in _by_ex(plan)


def test_missing_history_leaves_the_calendar_empty():
    plan = main.dividend_income_plan({"currency": "EUR", "dividendRate": 3}, None, as_of=AS_OF)
    assert plan["payments"] == []
    assert plan["frequency"] is None
    assert plan["annualDividendPerShare"] == 3
    assert main.dividend_income_plan({}, object(), as_of=AS_OF)["payments"] == []


if __name__ == "__main__":
    test_window_is_twelve_months_from_the_as_of_month()
    test_quarterly_payer_projects_four_dates_and_marks_the_declared_one()
    test_monthly_payer_fills_the_months_still_ahead()
    test_monthly_includes_the_current_month_when_it_has_not_gone_ex()
    test_semiannual_keeps_the_interim_and_the_final()
    test_annual_payer_projects_the_same_day_next_year()
    test_a_stale_cycle_is_not_extended_without_an_announcement()
    test_announced_date_is_kept_when_the_cycle_has_gone_quiet()
    test_unix_ex_date_is_read_as_a_utc_calendar_day()
    test_one_payment_and_a_matching_rate_sets_the_frequency()
    test_calendar_month_end_does_not_drift()
    test_passed_ex_date_stays_on_the_calendar_until_the_pay_date()
    test_unpaid_monthly_dividend_does_not_replace_the_next_ex_date()
    test_a_pay_date_already_passed_does_not_return_to_the_calendar()
    test_missing_history_leaves_the_calendar_empty()
    print("All portfolio calendar tests passed.")
