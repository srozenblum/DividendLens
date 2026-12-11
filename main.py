from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Optional
import asyncio
import random
import threading
import yfinance as yf
import math
import datetime
import json
import re
import statistics
from decimal import Decimal, ROUND_HALF_UP

from yahoo_cache import (
    YAHOO_CONCURRENCY,
    cached_balance_sheet,
    cached_cashflow,
    cached_dividend_date,
    cached_dividends,
    cached_financials,
    cached_fx_pairs,
    cached_info,
    cached_monthly_prices,
    cached_price_history,
    cached_statements,
    call_yahoo,
)

app = FastAPI()

# One request can refresh a whole watchlist. Above this, callers should page.
MAX_WATCHLIST_BATCH = 200


def safe_float(value):
    if value is None:
        return None
    try:
        f = float(value)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


# Yield is printed to 2 decimals (4.00%) and P/E to 1 decimal (15.0x).
# Score those displayed figures. 3.9999 is shown as 4.00% and must meet a
# 4% minimum; 15.04 is shown as 15.0x and must meet a 15x cap.
YIELD_DISPLAY_DECIMALS = 2
PER_DISPLAY_DECIMALS = 1


def displayed_number(value, digits):
    """Round the way the page prints the figure (JavaScript Number.toFixed)."""
    number = safe_float(value)
    if number is None:
        return None
    quantum = Decimal(1).scaleb(-int(digits))
    rounded = Decimal.from_float(number).quantize(quantum, rounding=ROUND_HALF_UP)
    return float(rounded)


def get_sector_profile(sector: str, industry: str) -> str:
    sec = (sector or "").lower()
    ind = (industry or "").lower()
    if "real estate" in sec or "reit" in ind:
        return "reit"
    if any(k in ind for k in ["bank", "savings", "mortgage", "credit"]):
        return "bank"
    if "utilities" in sec:
        return "utility"
    if "energy" in sec or any(k in ind for k in ["oil", "gas", "petroleum"]):
        return "oil"
    if "technology" in sec:
        return "tech"
    # "Insurance - Diversified" is an operating insurer, not a holding company.
    # Matching the bare word "diversified" made P/E not applicable and capped
    # AXA (CS.PA) at BUY no matter how cheap it was.
    if _is_holding_industry(ind):
        return "holding"
    return "default"


def _is_holding_industry(ind: str) -> bool:
    if "conglomerate" in ind or "holding" in ind:
        return True
    return ind.strip() in {
        "diversified",
        "diversified financials",
        "diversified financial services",
    }


def dividend_yield_percent(info: dict):
    """Forward yield as a percent (5.06 means 5.06%).

    This is dividendRate / price, with the existing dividendYield fallback.
    Recommendations use this figure. The trailing 12-month yield is
    display-only.
    """
    dividend_rate = safe_float(info.get("dividendRate")) or safe_float(info.get("lastDividendValue"))
    current_price = safe_float(info.get("currentPrice")) or safe_float(info.get("regularMarketPrice"))
    if dividend_rate and current_price and current_price > 0:
        return round((dividend_rate / current_price) * 100, 2)
    _dy_raw = safe_float(info.get("dividendYield", None))
    if _dy_raw is None or _dy_raw <= 0:
        return None
    if _dy_raw < 0.50:
        return round(_dy_raw * 100, 2)
    if _dy_raw > 30:
        return None
    return round(_dy_raw, 2)


# The label uses only these. Other ratios stay on the page as detail.
DEFAULT_YIELD_FLOOR = 4.0
DEFAULT_GROWER_FLOOR = 3.0
DEFAULT_BAND_PERCENT = 10.0
DEFAULT_AVERAGE_YEARS = 10
DEFAULT_CUT_LOOKBACK_YEARS = 5
MIN_PE_HISTORY_YEARS = 3
HISTORY_SAMPLE_DECIMALS = 4
# Cut years are listed this far back so a shorter or longer lookback can be
# applied without downloading the dividend history again.
DIVIDEND_CUT_SCAN_YEARS = 15


def _clamp_number(value, default, low, high):
    number = safe_float(value)
    if number is None:
        return default
    return min(high, max(low, float(number)))


def _clamp_int(value, default, low, high):
    number = safe_float(value)
    if number is None:
        return default
    return int(min(high, max(low, round(number))))


def default_score_settings():
    return {
        "yieldFloor": DEFAULT_YIELD_FLOOR,
        "growerFloor": DEFAULT_GROWER_FLOOR,
        "bandPercent": DEFAULT_BAND_PERCENT,
        "averageYears": DEFAULT_AVERAGE_YEARS,
        "cutLookbackYears": DEFAULT_CUT_LOOKBACK_YEARS,
    }


def resolve_score_settings(
    yield_floor=None,
    grower_floor=None,
    band_percent=None,
    average_years=None,
    cut_lookback_years=None,
    yieldFloor=None,
    growerFloor=None,
    bandPercent=None,
    averageYears=None,
    cutLookbackYears=None,
    min_yield=None,
    minYield=None,
    max_per=None,
    maxPer=None,
):
    """Accept the names the page sends and the older yield-floor aliases.

    min_yield / minYield still set the yield floor. max_per is accepted so
    older clients keep working, and it does not change the label: P/E is
    compared with the company's own history.
    """
    settings = default_score_settings()
    floor = yield_floor if yield_floor is not None else yieldFloor
    if floor is None:
        floor = min_yield if min_yield is not None else minYield
    grower = grower_floor if grower_floor is not None else growerFloor
    band = band_percent if band_percent is not None else bandPercent
    years = average_years if average_years is not None else averageYears
    lookback = cut_lookback_years if cut_lookback_years is not None else cutLookbackYears
    settings["yieldFloor"] = _clamp_number(floor, DEFAULT_YIELD_FLOOR, 0, 20)
    settings["growerFloor"] = _clamp_number(grower, DEFAULT_GROWER_FLOOR, 0, 20)
    settings["bandPercent"] = _clamp_number(band, DEFAULT_BAND_PERCENT, 1, 50)
    settings["averageYears"] = _clamp_int(years, DEFAULT_AVERAGE_YEARS, 3, 10)
    settings["cutLookbackYears"] = _clamp_int(lookback, DEFAULT_CUT_LOOKBACK_YEARS, 1, 15)
    return settings


# A cash payout above this percent warns. Exactly 100% is still covered.
FCF_PAYOUT_WARNING_PERCENT = 100.0


def _is_operating_insurer(industry: str) -> bool:
    """True for insurers whose cash flow is not a dividend-cover measure.

    Insurance brokers are left out: they run an operating business, so
    free cash flow still means something.
    """
    ind = (industry or "").lower()
    return "insurance" in ind and "broker" not in ind


def cash_payout_basis(sector: str, industry: str) -> str:
    """Which cash payout, if any, is meaningful for this company.

    "ffo" for REITs, "skipped" for banks and insurers, "fcf" otherwise.
    The bank profile already covers banks, savings, mortgage lenders and
    credit, matching get_sector_profile. Skipped ratios are not a warning.
    """
    profile = get_sector_profile(sector or "", industry or "")
    if profile == "bank":
        return "skipped"
    if profile == "reit":
        return "ffo"
    if _is_operating_insurer(industry):
        return "skipped"
    return "fcf"


def _flag(value) -> bool:
    """True only for a real boolean True. Missing and other types do not warn."""
    return value is True


def sustainability_warning(sector, industry, fcf_payout, fcf_deficit, dividend_cut) -> bool:
    """True when the dividend looks uncovered or was cut in recent years.

    Missing figures never warn. Banks and insurers ignore the cash payout.
    A payout of exactly 100% does not warn.
    """
    if _flag(dividend_cut):
        return True
    if cash_payout_basis(sector, industry) == "skipped":
        return False
    if _flag(fcf_deficit):
        return True
    payout = safe_float(fcf_payout)
    return payout is not None and payout > FCF_PAYOUT_WARNING_PERCENT


_SECTOR_NOTES = {
    "reit":    "REITs distribute most earnings as dividends. P/E ratio is not meaningful — focus on yield and P/B instead.",
    "bank":    "Banks are scored on forward yield and P/E. Debt/EBITDA and Price/Book are not used in the recommendation.",
    "utility": "Utilities carry structural debt to fund infrastructure. Higher debt ratios are normal and generally not a concern.",
    "oil":     "Oil & Gas companies are cyclical — profits and dividends depend heavily on commodity prices. Best bought when oil prices are low, not high.",
    "tech":    "Technology companies often trade at higher P/E ratios. However, for a dividend strategy, prefer established tech companies with consistent payouts over high-growth names.",
    "holding": "Holdings invest in other companies. Standard ratios like P/E and P/B are less meaningful — focus on dividend track record and debt levels.",
}


def _add_years(day, years):
    """Same calendar day, or 28 February when the target year has no 29."""
    try:
        return day.replace(year=day.year + int(years))
    except ValueError:
        return day.replace(year=day.year + int(years), day=28)


def _next_month(day):
    if day.month == 12:
        return datetime.date(day.year + 1, 1, 1)
    return datetime.date(day.year, day.month + 1, 1)


def _row_day_and_number(row, number_key):
    if isinstance(row, dict):
        day = row.get("date")
        number = row.get(number_key)
        if number is None and number_key == "close":
            number = row.get("price")
        if number is None and number_key == "yield":
            number = row.get("value")
    else:
        day, number = row[0], row[1]
    return _as_of_date(day), safe_float(number)


def historical_yield_samples(price_rows, dividend_rows, as_of=None, years=10):
    """Monthly trailing-12-month yield over the last `years` years.

    Each sample is the dividends with an ex-date in (that month's price
    date − 365 days, that date], divided by the last price of the month.
    A dividend dated exactly 365 days earlier is outside the window.
    The yield is rounded to 4 decimals before it is stored, so the average
    later uses the same figures in Python and in the browser.
    """
    as_of = _as_of_date(as_of)
    start = _add_years(as_of, -int(years))
    by_month = {}
    for row in price_rows or []:
        try:
            day, price = _row_day_and_number(row, "close")
        except (TypeError, ValueError, IndexError):
            continue
        if price is None or price <= 0 or day > as_of:
            continue
        key = (day.year, day.month)
        previous = by_month.get(key)
        if previous is None or day >= previous[0]:
            by_month[key] = (day, price)

    payments = []
    for row in dividend_rows or []:
        try:
            day, amount = _row_day_and_number(row, "amount")
        except (TypeError, ValueError, IndexError):
            continue
        if amount is None or amount <= 0 or day > as_of:
            continue
        payments.append((day, amount))
    payments.sort()

    samples = []
    cursor = datetime.date(start.year, start.month, 1)
    end_month = datetime.date(as_of.year, as_of.month, 1)
    while cursor <= end_month:
        point = by_month.get((cursor.year, cursor.month))
        if point is not None:
            day, price = point
            if start <= day <= as_of:
                window_start = day - datetime.timedelta(days=365)
                total = 0.0
                for ex_date, amount in payments:
                    if window_start < ex_date <= day:
                        total += amount
                yld = displayed_number((total / price) * 100.0, HISTORY_SAMPLE_DECIMALS)
                if yld is not None:
                    samples.append({"date": day.isoformat(), "yield": yld})
        cursor = _next_month(cursor)
    return samples


def historical_pe_points(price_rows, eps_rows, as_of=None, years=10):
    """Price at each fiscal year end divided by that year's EPS.

    Years with missing, zero or negative EPS are left out. The price is the
    last close on or before the fiscal period end. Each P/E is rounded to
    4 decimals.
    """
    as_of = _as_of_date(as_of)
    start = _add_years(as_of, -int(years))
    prices = []
    for row in price_rows or []:
        try:
            day, price = _row_day_and_number(row, "close")
        except (TypeError, ValueError, IndexError):
            continue
        if price is None or price <= 0 or day > as_of:
            continue
        prices.append((day, price))
    prices.sort()

    points = []
    for row in eps_rows or []:
        try:
            day, eps = _row_day_and_number(row, "eps")
        except (TypeError, ValueError, IndexError):
            continue
        if eps is None or eps <= 0 or day < start or day > as_of:
            continue
        price = None
        for price_day, price_value in prices:
            if price_day <= day:
                price = price_value
            else:
                break
        if price is None:
            continue
        pe = displayed_number(price / eps, HISTORY_SAMPLE_DECIMALS)
        if pe is None or pe <= 0:
            continue
        points.append({"date": day.isoformat(), "pe": pe})
    return points


def _median(values):
    """Middle value, or the mean of the two middle values when the count is even."""
    ordered = sorted(values)
    count = len(ordered)
    mid = count // 2
    if count % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def average_yield_samples(samples, as_of=None, years=DEFAULT_AVERAGE_YEARS):
    """Median of the monthly yields inside the last `years` years."""
    as_of = _as_of_date(as_of)
    start = _add_years(as_of, -int(years))
    kept = []
    for sample in samples or []:
        try:
            day, value = _row_day_and_number(sample, "yield")
        except (TypeError, ValueError, IndexError):
            continue
        if value is None or day < start or day > as_of:
            continue
        kept.append(value)
    if not kept:
        return None, 0
    return displayed_number(_median(kept), HISTORY_SAMPLE_DECIMALS), len(kept)


def average_pe_points(points, as_of=None, years=DEFAULT_AVERAGE_YEARS):
    """Median P/E of the fiscal years inside the window. One point per year."""
    as_of = _as_of_date(as_of)
    start = _add_years(as_of, -int(years))
    by_year = {}
    for point in points or []:
        try:
            day, value = _row_day_and_number(point, "pe")
        except (TypeError, ValueError, IndexError):
            continue
        if value is None or value <= 0 or day < start or day > as_of:
            continue
        previous = by_year.get(day.year)
        if previous is None or day >= previous[0]:
            by_year[day.year] = (day, value)
    if not by_year:
        return None, 0
    values = [item[1] for item in by_year.values()]
    return displayed_number(_median(values), HISTORY_SAMPLE_DECIMALS), len(values)


def band_state(current, average, higher_is_better, digits, band_percent):
    """better / near / worse, inclusive on the figures the page prints.

    The band is applied to the displayed average, then both edges are
    rounded the same way. A yield at or above the high edge is better.
    A P/E at or below the low edge is better.
    """
    shown = displayed_number(current, digits)
    base = displayed_number(average, digits)
    if shown is None or base is None or base <= 0:
        return None
    band = abs(float(band_percent)) / 100.0
    high = displayed_number(base * (1.0 + band), digits)
    low = displayed_number(base * (1.0 - band), digits)
    if high is None or low is None:
        return None
    if higher_is_better:
        if shown >= high:
            return "better"
        if shown <= low:
            return "worse"
        return "near"
    if shown <= low:
        return "better"
    if shown >= high:
        return "worse"
    return "near"


def format_floor_percent(value):
    shown = displayed_number(value, YIELD_DISPLAY_DECIMALS)
    if shown is None:
        return "4"
    if shown == int(shown):
        return str(int(shown))
    return f"{shown:.2f}".rstrip("0").rstrip(".")


def newest_cut_year(cut_years, lookback, as_of=None):
    """Most recent cut year inside the lookback, or None."""
    as_of = _as_of_date(as_of)
    latest = as_of.year - 1
    oldest = latest - int(lookback) + 1
    hits = []
    for year in cut_years or []:
        try:
            year = int(year)
        except (TypeError, ValueError):
            continue
        if oldest <= year <= latest:
            hits.append(year)
    return max(hits) if hits else None


def yield_comparison_line(current, average, state, years, short, pays):
    if not pays:
        return "Yield — · no dividend"
    shown = displayed_number(current, YIELD_DISPLAY_DECIMALS)
    text = "—" if shown is None else f"{shown:.2f}%"
    if short or average is None:
        return f"Yield {text} · not enough history ({state})"
    avg = displayed_number(average, YIELD_DISPLAY_DECIMALS)
    avg_text = "—" if avg is None else f"{avg:.2f}%"
    return f"Yield {text} · {int(years)}y median {avg_text} ({state})"


def pe_comparison_line(current, average, state, years, years_used, eps_status):
    if eps_status == "negative":
        return "P/E n/a · earnings are negative (worse)"
    if eps_status not in ("ok", "adjusted") or current is None:
        return "P/E n/a · not available (worse)"
    shown = displayed_number(current, PER_DISPLAY_DECIMALS)
    if years_used is None or int(years_used) < MIN_PE_HISTORY_YEARS or average is None:
        return f"P/E {shown:.1f} · not enough history (near)"
    avg = displayed_number(average, PER_DISPLAY_DECIMALS)
    return f"P/E {shown:.1f} · {int(years)}y median {avg:.1f} ({state})"


def valuation_reason(yield_state, pe_state, eps_status, pe_short):
    """One sentence for the label. The two 'better' case uses the short form."""
    if yield_state == "better" and pe_state == "better":
        return "Yield above its median and P/E below it"
    if yield_state == "better" and pe_state == "near" and not pe_short:
        return "Yield above its median"
    if yield_state == "near" and pe_state == "better":
        return "P/E below its median"
    if yield_state == "better" and pe_state == "worse" and eps_status == "negative":
        return "Yield above its median but earnings are negative"
    if yield_state == "better" and pe_state == "worse" and eps_status == "missing":
        return "Yield above its median but P/E is unavailable"
    if yield_state == "better" and pe_state == "worse":
        return "Yield above its median but P/E above it"
    if yield_state == "worse" and pe_state == "better":
        return "P/E below its median but yield below it"
    if yield_state == "near" and pe_state == "near" and pe_short:
        return "Yield near its median and P/E not enough history"
    if yield_state == "near" and pe_state == "near":
        return "Yield and P/E are near their medians"
    if yield_state == "better" and pe_short:
        return "Yield above its median"
    if yield_state == "worse" and pe_short:
        return "Yield below its median"
    if yield_state == "worse" and pe_state == "near" and not pe_short and eps_status == "ok":
        return "Yield below its median"
    if yield_state == "near" and pe_state == "worse" and eps_status == "negative":
        return "Earnings are negative"
    if yield_state == "near" and pe_state == "worse" and eps_status == "missing":
        return "P/E is unavailable"
    if yield_state == "near" and pe_state == "worse":
        return "P/E above its median"
    if yield_state == "worse" and pe_state == "worse" and eps_status == "negative":
        return "Yield below its median and earnings are negative"
    if yield_state == "worse" and pe_state == "worse" and eps_status == "missing":
        return "Yield below its median and P/E is unavailable"
    if yield_state == "worse" and pe_state == "worse":
        return "Yield below its median and P/E above it"
    if yield_state == "worse" and eps_status == "negative":
        return "Yield below its median and earnings are negative"
    if yield_state == "worse" and eps_status == "missing":
        return "Yield below its median and P/E is unavailable"
    return "Yield and P/E are mixed versus their medians"


def _eps_from_income(info):
    """Earnings per share from net income and shares, in price-currency units.

    None when the inputs are missing, the profit is not positive, or the
    statement currency is not the price currency. A different currency is
    left alone: converting it would need a fresh rate on every quote.
    """
    info = info or {}
    net = safe_float(info.get("netIncomeToCommon"))
    shares = safe_float(info.get("sharesOutstanding"))
    if net is None or shares is None or shares <= 0 or net <= 0:
        return None
    financial = str(info.get("financialCurrency") or "").strip()
    quoted = str(info.get("currency") or "").strip()
    if not financial or not quoted:
        return None
    fin_major, fin_scale = major_currency(financial)
    price_major, price_scale = major_currency(quoted)
    if not fin_major or fin_major != price_major or fin_scale <= 0 or price_scale <= 0:
        return None
    return (net / shares) * (price_scale / fin_scale)


def current_pe_status(info, price=None):
    """(eps status, trailing P/E). Negative or missing EPS is not a P/E.

    A positive trailing P/E with no EPS field is treated as positive earnings,
    because that is how some quote payloads arrive. A forward P/E does not
    stand in for missing earnings. When Yahoo's trailing EPS is more than
    50% away from net income divided by shares, the P/E uses that calculation
    and the status is "adjusted".
    """
    info = info or {}
    eps = safe_float(info.get("trailingEps"))
    trailing_pe = safe_float(info.get("trailingPE"))
    if trailing_pe is not None and trailing_pe <= 0:
        trailing_pe = None
    if price is None:
        price = safe_float(info.get("currentPrice") or info.get("regularMarketPrice"))
    else:
        price = safe_float(price)
    eps_calc = _eps_from_income(info)
    if (
        eps_calc is not None
        and eps is not None
        and eps > 0
        and price is not None
        and price > 0
        and abs(eps - eps_calc) / eps_calc > 0.50
    ):
        return "adjusted", price / eps_calc
    if eps is not None and eps <= 0:
        return "negative", None
    if eps is not None and eps > 0:
        pe = trailing_pe
        if pe is None and price and price > 0:
            pe = price / eps
        if pe is None or pe <= 0:
            return "missing", None
        return "ok", pe
    if trailing_pe is not None and trailing_pe > 0:
        return "ok", trailing_pe
    return "missing", None


def score_metrics(
    sector: str = "",
    industry: str = "",
    per=None,
    dividend_yield=None,
    debt_to_ebitda=None,
    price_to_book=None,
    payout_percent=None,
    yield_average=None,
    pe_average=None,
    pe_years_used=None,
    years_raised=None,
    dividend_cut=False,
    dividend_cut_year=None,
    dividend_cut_years=None,
    eps_status=None,
    yield_samples=None,
    pe_points=None,
    as_of=None,
    yield_floor: float = DEFAULT_YIELD_FLOOR,
    grower_floor: float = DEFAULT_GROWER_FLOOR,
    band_percent: float = DEFAULT_BAND_PERCENT,
    average_years: int = DEFAULT_AVERAGE_YEARS,
    cut_lookback_years: int = DEFAULT_CUT_LOOKBACK_YEARS,
    fcf_payout=None,
    fcf_deficit=False,
) -> dict:
    """Label from yield and P/E versus this company's own history, plus a cut filter.

    The browser ports this function (static/scoring.js) so a watchlist row
    can be re-labeled when the settings change, without calling Yahoo again.

    Debt, book value, payout and the cash-flow payout are still scored for
    the details section. They do not change the label. A dividend cut in the
    lookback sets the label to fails_filter. A company that does not pay a
    dividend stays avoid_no_dividends even if it also cut one.
    """
    profile = get_sector_profile(sector or "", industry or "")
    as_of = _as_of_date(as_of) if as_of is not None else datetime.date.today()
    average_years = _clamp_int(average_years, DEFAULT_AVERAGE_YEARS, 3, 10)
    cut_lookback_years = _clamp_int(cut_lookback_years, DEFAULT_CUT_LOOKBACK_YEARS, 1, 15)
    band_percent = _clamp_number(band_percent, DEFAULT_BAND_PERCENT, 1, 50)
    yield_floor = _clamp_number(yield_floor, DEFAULT_YIELD_FLOOR, 0, 20)
    grower_floor = _clamp_number(grower_floor, DEFAULT_GROWER_FLOOR, 0, 20)

    if yield_samples is not None:
        yield_average, _months = average_yield_samples(yield_samples, as_of, average_years)
    if pe_points is not None:
        pe_average, pe_years_used = average_pe_points(pe_points, as_of, average_years)

    per = safe_float(per)
    if per is not None and per <= 0:
        if eps_status is None:
            eps_status = "negative"
        per = None
    if eps_status not in ("ok", "adjusted", "negative", "missing"):
        eps_status = "missing" if per is None else "ok"
    if eps_status in ("ok", "adjusted") and per is None:
        eps_status = "missing"

    dividend_yield = safe_float(dividend_yield)
    shown_yield = displayed_number(dividend_yield, YIELD_DISPLAY_DECIMALS)
    pays = shown_yield is not None and shown_yield > 0

    debt_to_ebitda = safe_float(debt_to_ebitda)
    price_to_book = safe_float(price_to_book)
    payout_percent = safe_float(payout_percent)

    if dividend_cut_years is not None and not isinstance(dividend_cut_years, (list, tuple)):
        dividend_cut_years = [dividend_cut_years]
    if dividend_cut_years is not None:
        dividend_cut_year = newest_cut_year(dividend_cut_years, cut_lookback_years, as_of)
        dividend_cut = dividend_cut_year is not None
    else:
        dividend_cut = dividend_cut is True

    yield_short = False
    if not pays:
        yield_state = "none"
    elif yield_average is None or (displayed_number(yield_average, YIELD_DISPLAY_DECIMALS) or 0) <= 0:
        yield_state = "near"
        yield_short = True
    else:
        yield_state = band_state(
            dividend_yield, yield_average, True, YIELD_DISPLAY_DECIMALS, band_percent,
        ) or "near"

    pe_short = False
    if eps_status == "negative":
        pe_state = "worse"
    elif eps_status == "missing":
        pe_state = "worse"
    elif pe_years_used is None or int(pe_years_used) < MIN_PE_HISTORY_YEARS or pe_average is None:
        pe_state = "near"
        pe_short = True
    else:
        pe_state = band_state(
            per, pe_average, False, PER_DISPLAY_DECIMALS, band_percent,
        ) or "near"

    try:
        raised = int(years_raised)
    except (TypeError, ValueError):
        raised = 0
    if raised < 0:
        raised = 0

    if not pays:
        overall = "avoid_no_dividends"
        reason = "Does not pay a dividend"
    elif dividend_cut:
        overall = "fails_filter"
        if dividend_cut_year:
            reason = f"Cut its dividend in {int(dividend_cut_year)}"
        else:
            reason = "Cut its dividend"
    else:
        both_better = yield_state == "better" and pe_state == "better"
        any_better = yield_state == "better" or pe_state == "better"
        any_worse = yield_state == "worse" or pe_state == "worse"
        shown_floor = displayed_number(yield_floor, YIELD_DISPLAY_DECIMALS)
        shown_grower = displayed_number(grower_floor, YIELD_DISPLAY_DECIMALS)
        meets_floor = shown_yield is not None and shown_floor is not None and shown_yield >= shown_floor
        meets_grower = (
            shown_yield is not None
            and shown_grower is not None
            and shown_yield >= shown_grower
            and raised >= average_years
        )
        would_buy = any_better and not any_worse
        if both_better and meets_floor:
            overall = "strong_buy"
        elif would_buy and (meets_floor or meets_grower):
            overall = "buy"
        elif any_worse and not any_better:
            overall = "avoid_overvalued"
        else:
            overall = "neutral"
        if overall == "neutral" and would_buy and not (meets_floor or meets_grower):
            reason = f"Yield below {format_floor_percent(yield_floor)}%"
        else:
            reason = valuation_reason(yield_state, pe_state, eps_status, pe_short)

    if debt_to_ebitda is None:
        debt_score = "unavailable"
    elif profile == "utility":
        debt_score = "safe" if debt_to_ebitda < 4 else ("moderate" if debt_to_ebitda <= 5 else "high")
    else:
        debt_score = "safe" if debt_to_ebitda < 3 else ("moderate" if debt_to_ebitda <= 4 else "high")

    if profile == "holding":
        book_score = "not_applicable"
    elif price_to_book is None:
        book_score = "unavailable"
    elif profile == "bank":
        book_score = "buy" if price_to_book < 1 else ("fair" if price_to_book <= 1.5 else "expensive")
    elif profile == "reit":
        book_score = "buy" if price_to_book < 1.2 else ("fair" if price_to_book <= 2 else "expensive")
    else:
        book_score = "buy" if price_to_book < 1 else ("fair" if price_to_book <= 2 else "expensive")

    if profile == "holding":
        payout_score = "not_applicable"
    elif payout_percent is None:
        payout_score = "unavailable"
    elif payout_percent < 40:
        payout_score = "low"
    elif payout_percent <= 60:
        payout_score = "healthy"
    elif payout_percent <= 80:
        payout_score = "high"
    else:
        payout_score = "very_high"

    # The cut still counts as a sustainability fact for the details section.
    # It does not downgrade the label; the filter above already decided.
    warning = sustainability_warning(sector, industry, fcf_payout, fcf_deficit, dividend_cut)

    return {
        "perScore": pe_state,
        "yieldScore": yield_state,
        "debtScore": debt_score,
        "bookScore": book_score,
        "payoutScore": payout_score,
        "overallRecommendation": overall,
        "reason": reason,
        "yieldLine": yield_comparison_line(
            dividend_yield, yield_average, yield_state, average_years, yield_short, pays,
        ),
        "peLine": pe_comparison_line(
            per, pe_average, pe_state, average_years, 0 if pe_years_used is None else pe_years_used, eps_status,
        ),
        "yieldState": yield_state,
        "peState": pe_state,
        "yieldShort": yield_short,
        "peShort": pe_short,
        "averageYears": average_years,
        "yieldAverage": None if yield_average is None else displayed_number(yield_average, HISTORY_SAMPLE_DECIMALS),
        "peAverage": None if pe_average is None else displayed_number(pe_average, HISTORY_SAMPLE_DECIMALS),
        "peYearsUsed": 0 if pe_years_used is None else int(pe_years_used),
        "epsStatus": eps_status,
        "dividendCutYear": int(dividend_cut_year) if dividend_cut and dividend_cut_year else None,
        "sustainabilityWarning": warning,
        "sectorProfile": profile,
        "sectorNote": _SECTOR_NOTES.get(profile),
    }


def score_stock(
    info: dict,
    debt_to_ebitda,
    settings=None,
    yield_average=None,
    pe_average=None,
    pe_years_used=None,
    years_raised=None,
    dividend_cut=False,
    dividend_cut_year=None,
    dividend_cut_years=None,
    yield_samples=None,
    pe_points=None,
    as_of=None,
    fcf_payout=None,
    fcf_deficit=False,
) -> dict:
    info = info or {}
    settings = settings or {}
    status, per = current_pe_status(info)
    payout = safe_float(info.get("payoutRatio"))
    return score_metrics(
        sector=info.get("sector") or "",
        industry=info.get("industry") or "",
        per=per,
        dividend_yield=dividend_yield_percent(info),
        debt_to_ebitda=debt_to_ebitda,
        price_to_book=safe_float(info.get("priceToBook")),
        payout_percent=None if payout is None else payout * 100,
        yield_average=yield_average,
        pe_average=pe_average,
        pe_years_used=pe_years_used,
        years_raised=years_raised,
        dividend_cut=dividend_cut,
        dividend_cut_year=dividend_cut_year,
        dividend_cut_years=dividend_cut_years,
        eps_status=status,
        yield_samples=yield_samples,
        pe_points=pe_points,
        as_of=as_of,
        yield_floor=settings.get("yieldFloor", DEFAULT_YIELD_FLOOR),
        grower_floor=settings.get("growerFloor", DEFAULT_GROWER_FLOOR),
        band_percent=settings.get("bandPercent", DEFAULT_BAND_PERCENT),
        average_years=settings.get("averageYears", DEFAULT_AVERAGE_YEARS),
        cut_lookback_years=settings.get("cutLookbackYears", DEFAULT_CUT_LOOKBACK_YEARS),
        fcf_payout=fcf_payout,
        fcf_deficit=fcf_deficit,
    )


def dividend_growth_trend(stock) -> str:
    try:
        divs = getattr(stock, "dividends", None)
        if divs is None:
            return "insufficient_data"
        try:
            if len(divs) == 0:
                return "insufficient_data"
        except TypeError:
            return "insufficient_data"

        as_of = datetime.date.today()
        rates = _rates_by_year(divs, as_of)
        latest = as_of.year - 1
        values = [rates[year] for year in range(latest - 4, latest + 1) if year in rates]
        if len(values) < 2:
            return "insufficient_data"
        values = values[-3:]

        if all(values[i] < values[i + 1] for i in range(len(values) - 1)):
            return "growing"

        max_v, min_v = max(values), min(values)
        if max_v > 0 and (max_v - min_v) / max_v < 0.10:
            return "stable"

        return "declining"
    except Exception:
        return "insufficient_data"


EXCHANGE_PRIORITY = [
    # Spanish
    "MCE", "BME", "MAD",
    # American
    "NMS", "NYQ", "NGM", "PCX", "ASE",
    # Major European
    "LSE", "PAR", "XETRA", "GER", "FRA", "AMS", "MIL", "STO",
    # Others
    "TOR", "ASX", "HKG", "TSE",
]

_EXCHANGE_LABEL = {
    "NMS": "NASDAQ", "NGM": "NASDAQ",
    "NYQ": "NYSE",   "PCX": "NYSE",
    "MCE": "BME (Madrid)", "BME": "BME (Madrid)", "MAD": "BME (Madrid)",
    "LSE": "London",
    "PAR": "Paris",
    "XETRA": "XETRA", "GER": "XETRA",
    "FRA": "Frankfurt",
    "MIL": "Milan",
    "AMS": "Amsterdam",
    "STO": "Stockholm",
}

_NAME_SUFFIXES = re.compile(
    r'\b(inc|plc|n\.?v\.?|s\.?a\.?|corp|ltd|ag|se|co|llc|lp|group)\b\.?$',
    re.IGNORECASE,
)

def _norm_name(name: str) -> str:
    name = re.sub(r"\s+", " ", str(name or "").lower()).strip()
    name = _NAME_SUFFIXES.sub("", name).strip().rstrip(",")
    return name


def _exch_rank(exch: str) -> int:
    try:
        return EXCHANGE_PRIORITY.index(exch)
    except ValueError:
        return len(EXCHANGE_PRIORITY)


def rank_search_quotes(quotes, query: str) -> list:
    """Turn Yahoo search quotes into the rows the suggestion box shows.

    Different symbols are kept. Collapsing every "AXA" into one row and then
    sorting by a fixed exchange list dropped CS.PA whenever a US listing of
    the same short name ranked higher than Paris. An exact name match stays
    ahead of a name that merely starts with the query (Axalta).
    """
    q = str(query or "").strip()
    q_symbol = q.upper()
    q_name = _norm_name(q)
    candidates = []
    seen_symbols = set()
    for raw in quotes or []:
        if not isinstance(raw, dict):
            continue
        symbol = str(raw.get("symbol") or "").strip()
        if not symbol:
            continue
        key = symbol.upper()
        if key in seen_symbols:
            continue
        seen_symbols.add(key)
        name = raw.get("shortname") or raw.get("longname") or symbol
        name = name if isinstance(name, str) else symbol
        exchange = raw.get("exchange") or ""
        exchange = exchange if isinstance(exchange, str) else ""
        sector = raw.get("sector") or ""
        industry = raw.get("industry") or ""
        sector = sector if isinstance(sector, str) else ""
        industry = industry if isinstance(industry, str) else ""
        norm = _norm_name(name)
        exact_symbol = key == q_symbol
        exact_name = bool(q_name) and norm == q_name
        starts = bool(q_name) and norm.startswith(q_name)
        score = raw.get("score")
        try:
            score = float(score)
            if score != score:
                score = 0.0
        except (TypeError, ValueError):
            score = 0.0
        candidates.append({
            "symbol": symbol,
            "name": name,
            "exchange": exchange,
            "sector": sector,
            "industry": industry,
            "_rank": (
                0 if exact_symbol else 1,
                0 if exact_name else (1 if starts else 2),
                -score,
                _exch_rank(exchange),
                key,
            ),
        })
    candidates.sort(key=lambda item: item["_rank"])
    rows = []
    for item in candidates[:6]:
        item = dict(item)
        item.pop("_rank", None)
        item["exchangeLabel"] = _EXCHANGE_LABEL.get(item["exchange"], item["exchange"])
        rows.append(item)
    return rows


@app.get("/api/search")
async def search_tickers(q: str):
    try:
        results = yf.Search(q)
        quotes = results.quotes or []
        return rank_search_quotes(quotes, q)
    except Exception:
        return []


class _DividendSeries:
    """Small stand-in so dividend_growth_trend can read a series it did not fetch."""

    def __init__(self, dividends):
        self.dividends = dividends


def _debt_to_ebitda(info, symbol, fresh):
    """Same Debt/EBITDA rule as before: info first, statements only if that is missing."""
    total_debt = safe_float(info.get("totalDebt"))
    ebitda = safe_float(info.get("ebitda"))
    if total_debt is not None and ebitda and ebitda > 0:
        return total_debt / ebitda
    try:
        bs, fin = cached_statements(symbol, fresh=fresh)
        if bs is not None and not getattr(bs, "empty", True):
            for label in ["Total Debt", "Long Term Debt"]:
                if label in bs.index:
                    value = safe_float(bs.loc[label].iloc[0])
                    if value is not None:
                        total_debt = value
                        break
        if fin is not None and not getattr(fin, "empty", True):
            for label in ["EBITDA", "Ebitda"]:
                if label in fin.index:
                    value = safe_float(fin.loc[label].iloc[0])
                    if value is not None:
                        ebitda = value
                        break
        if total_debt is not None and ebitda and ebitda > 0:
            return total_debt / ebitda
    except Exception:
        return None
    return None


def _run_side_by_side(jobs):
    """Run callables on threads and return their values. A failure is None.

    One job stays on this thread. The cache and the Yahoo semaphore are
    already safe to share across threads.
    """
    if len(jobs) <= 1:
        out = {"dividends": None, "cashflow": None}
        if jobs:
            name, fn = jobs[0]
            try:
                out[name] = fn()
            except Exception:
                out[name] = None
        return out

    boxes = {}
    threads = []
    for name, fn in jobs:
        box = {}
        boxes[name] = box

        def run(fn=fn, box=box):
            try:
                box["value"] = fn()
            except Exception:
                box["error"] = True

        thread = threading.Thread(target=run)
        threads.append(thread)
        thread.start()
    for thread in threads:
        thread.join()
    out = {"dividends": None, "cashflow": None}
    for name, box in boxes.items():
        out[name] = None if box.get("error") else box.get("value")
    return out


def _load_quote_bundle(symbol, fresh):
    """Quote, dividends, monthly prices and the income statement, together.

    The price chart is not in this bundle. Cash flow is fetched afterwards,
    and only when the sector uses it, so a bank does not pay for that call.
    """
    jobs = [
        ("info", lambda: cached_info(symbol, fresh=fresh)),
        ("dividends", lambda: cached_dividends(symbol, fresh=fresh)),
        ("prices", lambda: cached_monthly_prices(symbol, fresh=fresh)),
        ("financials", lambda: cached_financials(symbol, fresh=fresh)),
        ("balance", lambda: cached_balance_sheet(symbol, fresh=fresh)),
    ]
    return _run_side_by_side(jobs)


def _build_analysis(ticker: str, settings=None, fresh: bool = False, include_history: bool = True):
    """Shared scoring path for /api/analyze and the watchlist.

    The watchlist skips the price chart and the dividend calendar. Everything
    that feeds the recommendation, the two yields, and the dividend trend is
    the same data and the same functions either way.
    """
    try:
        settings = settings or default_score_settings()
        symbol = str(ticker or "").strip()
        loaded = _load_quote_bundle(symbol, fresh)
        info = loaded.get("info") or {}
        if not info or not info.get("quoteType"):
            raise HTTPException(status_code=404, detail=f"Ticker '{ticker}' not found.")

        price = safe_float(info.get("currentPrice") or info.get("regularMarketPrice"))
        if price is None:
            raise HTTPException(status_code=404, detail=f"No price data available for '{ticker}'.")

        dividend_yield = dividend_yield_percent(info)
        pays_dividends = dividend_yield is not None and dividend_yield > 0

        sector = info.get("sector") or ""
        industry = info.get("industry") or ""
        basis = cash_payout_basis(sector, industry)
        # Chart, calendar and cash flow share one wave. Debt statements stay
        # out of it when the quote already has the ratio.
        extra_jobs = []
        if basis != "skipped":
            extra_jobs.append(("cashflow", lambda: cached_cashflow(symbol, fresh=fresh)))
        if include_history:
            extra_jobs.append(("calendar", lambda: cached_dividend_date(symbol, fresh=fresh)))
            extra_jobs.append(("chart", lambda: cached_price_history(symbol, fresh=fresh)))
        extra = _run_side_by_side(extra_jobs) if extra_jobs else {}
        debt_to_ebitda = _debt_to_ebitda(info, symbol, fresh)
        last_dividend_date = extra.get("calendar") if include_history else None
        price_history = extra.get("chart") or [] if include_history else []

        eps_status, per_raw = current_pe_status(info, price)
        payout = safe_float(info.get("payoutRatio"))
        ptb = safe_float(info.get("priceToBook"))
        payout_percent = None if payout is None else payout * 100
        divs = loaded.get("dividends")
        try:
            sustainability = assemble_sustainability(sector, industry, divs, extra.get("cashflow"))
        except Exception:
            sustainability = empty_sustainability()
        as_of = datetime.date.today()
        price_rows = loaded.get("prices") or []
        dividend_rows = [
            {"date": ex_date.isoformat(), "amount": amount}
            for ex_date, amount in _dividend_payments(divs)
        ]
        try:
            yield_samples = historical_yield_samples(price_rows, dividend_rows, as_of, years=10)
        except Exception:
            yield_samples = []
        try:
            pe_points = historical_pe_points(
                price_rows,
                annual_eps_points(loaded.get("financials"), loaded.get("balance")),
                as_of,
                years=10,
            )
        except Exception:
            pe_points = []
        scores = score_metrics(
            sector=sector,
            industry=industry,
            per=per_raw,
            dividend_yield=dividend_yield,
            debt_to_ebitda=debt_to_ebitda,
            price_to_book=ptb,
            payout_percent=payout_percent,
            years_raised=sustainability.get("yearsDividendRaised"),
            dividend_cut_years=sustainability.get("dividendCutYears") or [],
            eps_status=eps_status,
            yield_samples=yield_samples,
            pe_points=pe_points,
            as_of=as_of.isoformat(),
            yield_floor=settings.get("yieldFloor", DEFAULT_YIELD_FLOOR),
            grower_floor=settings.get("growerFloor", DEFAULT_GROWER_FLOOR),
            band_percent=settings.get("bandPercent", DEFAULT_BAND_PERCENT),
            average_years=settings.get("averageYears", DEFAULT_AVERAGE_YEARS),
            cut_lookback_years=settings.get("cutLookbackYears", DEFAULT_CUT_LOOKBACK_YEARS),
            fcf_payout=sustainability["fcfPayout"],
            fcf_deficit=sustainability["fcfDeficit"],
        )
        dividend_trend = dividend_growth_trend(_DividendSeries(divs))
        try:
            yield_summary = summarize_dividend_yields(divs, price, dividend_yield)
        except Exception:
            yield_summary = empty_yield_summary()
        # Price, the forward dividend and the payment dates are already in
        # `info` and `divs`. Building the income plan here does not fetch
        # anything else, so a portfolio refresh stays on this light path.
        try:
            income_plan = dividend_income_plan(info, divs)
        except Exception:
            income_plan = empty_income_plan(info)

        full = {
            "companyName": info.get("longName") or info.get("shortName") or symbol.upper(),
            "ticker": symbol.upper(),
            "currentPrice": price,
            "currency": info.get("currency", "USD"),
            "exchange": info.get("exchange", ""),
            "sector": info.get("sector", ""),
            "industry": info.get("industry", ""),
            "metrics": {
                "per": round(per_raw, 2) if per_raw is not None else None,
                "dividendYield": dividend_yield,
                "yieldAverage": scores.get("yieldAverage"),
                "peAverage": scores.get("peAverage"),
                "peYearsUsed": scores.get("peYearsUsed"),
                "epsStatus": eps_status,
                "trailingDividendYield": yield_summary["trailingDividendYield"],
                "yieldComparison": yield_summary["yieldComparison"],
                "payoutRatio": round(payout_percent, 2) if payout_percent is not None else None,
                "priceToBook": round(ptb, 2) if ptb is not None else None,
                "debtToEbitda": round(debt_to_ebitda, 2) if debt_to_ebitda is not None else None,
                "fcfPayout": sustainability["fcfPayout"],
                "fcfPayoutBasis": sustainability["fcfPayoutBasis"],
                "fcfDeficit": sustainability["fcfDeficit"],
                "yearsDividendPaid": sustainability["yearsDividendPaid"],
                "yearsDividendRaised": sustainability["yearsDividendRaised"],
                "dividendCagr5y": sustainability["dividendCagr5y"],
                "dividendCutRecent": scores.get("dividendCutYear") is not None,
                "dividendCutYear": scores.get("dividendCutYear"),
            },
            # Exact inputs score_metrics used. The watchlist stores these so
            # the label can be recomputed when the settings change, without
            # calling Yahoo again. Samples cover 10 years; the year setting
            # picks the window.
            "scoringInputs": {
                "sector": info.get("sector") or "",
                "industry": info.get("industry") or "",
                "per": per_raw,
                "dividendYield": dividend_yield,
                "debtToEbitda": debt_to_ebitda,
                "priceToBook": ptb,
                "payoutRatio": payout_percent,
                "fcfPayout": sustainability["fcfPayout"],
                "fcfDeficit": sustainability["fcfDeficit"],
                "dividendCutRecent": scores.get("dividendCutYear") is not None,
                "dividendCutYear": scores.get("dividendCutYear"),
                "dividendCutYears": sustainability.get("dividendCutYears") or [],
                "yearsDividendRaised": sustainability.get("yearsDividendRaised"),
                "epsStatus": eps_status,
                "yieldSamples": yield_samples,
                "pePoints": pe_points,
                "asOf": as_of.isoformat(),
                "yieldAverage": scores.get("yieldAverage"),
                "peAverage": scores.get("peAverage"),
                "peYearsUsed": scores.get("peYearsUsed"),
            },
            "dividendInfo": {
                "paysDividends": pays_dividends,
                "dividendRate": safe_float(info.get("dividendRate")),
                "lastDividendDate": last_dividend_date,
            },
            "priceHistory": price_history,
            "scores": scores,
            "dividendTrend": dividend_trend,
            "incomePlan": income_plan,
        }
        if include_history:
            return full
        # Every field the watchlist stores and re-scores from when the sliders move.
        # incomePlan is the same object the portfolio uses, so a batch refresh
        # does not need a second pass over the tickers.
        return {
            "companyName": full["companyName"],
            "ticker": full["ticker"],
            "sector": full["sector"],
            "industry": full["industry"],
            "metrics": full["metrics"],
            "scoringInputs": full["scoringInputs"],
            "scores": full["scores"],
            "dividendTrend": full["dividendTrend"],
            "incomePlan": full["incomePlan"],
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _watchlist_row(ticker: str, settings=None, fresh: bool = False):
    return _build_analysis(ticker, settings, fresh, include_history=False)


def _settings_from_request(
    min_yield, max_per, minYield, maxPer,
    yield_floor, grower_floor, band_percent, average_years, cut_lookback_years,
    yieldFloor, growerFloor, bandPercent, averageYears, cutLookbackYears,
):
    return resolve_score_settings(
        yield_floor=yield_floor,
        grower_floor=grower_floor,
        band_percent=band_percent,
        average_years=average_years,
        cut_lookback_years=cut_lookback_years,
        yieldFloor=yieldFloor,
        growerFloor=growerFloor,
        bandPercent=bandPercent,
        averageYears=averageYears,
        cutLookbackYears=cutLookbackYears,
        min_yield=min_yield,
        minYield=minYield,
        max_per=max_per,
        maxPer=maxPer,
    )


@app.get("/api/analyze/{ticker}")
async def analyze_ticker(
    ticker: str,
    min_yield: Optional[float] = None,
    max_per: Optional[float] = None,
    minYield: Optional[float] = None,
    maxPer: Optional[float] = None,
    yield_floor: Optional[float] = None,
    grower_floor: Optional[float] = None,
    band_percent: Optional[float] = None,
    average_years: Optional[int] = None,
    cut_lookback_years: Optional[int] = None,
    yieldFloor: Optional[float] = None,
    growerFloor: Optional[float] = None,
    bandPercent: Optional[float] = None,
    averageYears: Optional[int] = None,
    cutLookbackYears: Optional[int] = None,
    fresh: bool = False,
):
    settings = _settings_from_request(
        min_yield, max_per, minYield, maxPer,
        yield_floor, grower_floor, band_percent, average_years, cut_lookback_years,
        yieldFloor, growerFloor, bandPercent, averageYears, cutLookbackYears,
    )
    try:
        return await asyncio.to_thread(_build_analysis, ticker, settings, fresh, True)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/watchlist/{ticker}")
async def watchlist_ticker(
    ticker: str,
    min_yield: Optional[float] = None,
    max_per: Optional[float] = None,
    minYield: Optional[float] = None,
    maxPer: Optional[float] = None,
    yield_floor: Optional[float] = None,
    grower_floor: Optional[float] = None,
    band_percent: Optional[float] = None,
    average_years: Optional[int] = None,
    cut_lookback_years: Optional[int] = None,
    yieldFloor: Optional[float] = None,
    growerFloor: Optional[float] = None,
    bandPercent: Optional[float] = None,
    averageYears: Optional[int] = None,
    cutLookbackYears: Optional[int] = None,
    fresh: bool = False,
):
    """One watchlist row: the inputs the live recommendation uses, both yields, trend, name and sector."""
    settings = _settings_from_request(
        min_yield, max_per, minYield, maxPer,
        yield_floor, grower_floor, band_percent, average_years, cut_lookback_years,
        yieldFloor, growerFloor, bandPercent, averageYears, cutLookbackYears,
    )
    try:
        return await asyncio.to_thread(_watchlist_row, ticker, settings, fresh)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class WatchlistBatch(BaseModel):
    symbols: list[str] = Field(default_factory=list)
    min_yield: Optional[float] = None
    max_per: Optional[float] = None
    minYield: Optional[float] = None
    maxPer: Optional[float] = None
    yield_floor: Optional[float] = None
    grower_floor: Optional[float] = None
    band_percent: Optional[float] = None
    average_years: Optional[int] = None
    cut_lookback_years: Optional[int] = None
    yieldFloor: Optional[float] = None
    growerFloor: Optional[float] = None
    bandPercent: Optional[float] = None
    averageYears: Optional[int] = None
    cutLookbackYears: Optional[int] = None
    fresh: bool = False


def _unique_symbols(symbols) -> list:
    ordered = []
    seen = set()
    for raw in symbols or []:
        text = str(raw or "").strip()
        if not text:
            continue
        key = text.upper()
        if key in seen:
            continue
        seen.add(key)
        ordered.append(text)
        if len(ordered) >= MAX_WATCHLIST_BATCH:
            break
    return ordered


def _json_value(value):
    """A JSON value. NaN and infinity become null so one bad figure cannot abort a refresh."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, str):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _json_value(item())
        except Exception:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _json_line(payload) -> str:
    return json.dumps(_json_value(payload), separators=(",", ":"), allow_nan=False)


def _error_text(exc) -> str:
    detail = getattr(exc, "detail", None)
    if isinstance(detail, str) and detail:
        return detail
    return str(exc)


# A cold start often gets an empty Yahoo payload or a rate limit. Try the
# ticker again before telling the page it failed. The wait sits outside the
# concurrency slot so other tickers can use it.
WATCHLIST_FETCH_ATTEMPTS = 3


def _watchlist_retry_delay(attempt):
    """Seconds after a failed attempt. First wait is about 1s, then about 3s."""
    base = 1.0 if attempt <= 0 else 3.0
    return base + random.uniform(0, 0.25)


def _watchlist_row_usable(data):
    """True when the row has the fields the watchlist stores."""
    if not isinstance(data, dict):
        return False
    if not str(data.get("ticker") or "").strip():
        return False
    metrics = data.get("metrics")
    scores = data.get("scores")
    if not isinstance(metrics, dict) or not isinstance(scores, dict):
        return False
    return bool(scores.get("overallRecommendation"))


async def iter_watchlist_rows(symbols, min_yield: float = 4.0, max_per: float = 15.0, fresh: bool = False, settings=None):
    """Yield watchlist rows as each ticker finishes. Order is completion order."""
    if settings is None:
        settings = resolve_score_settings(min_yield=min_yield, max_per=max_per)
    cleaned = _unique_symbols(symbols)
    if not cleaned:
        return
    slot = asyncio.Semaphore(YAHOO_CONCURRENCY)
    queue = asyncio.Queue()

    async def worker(symbol):
        error = "Could not read this ticker."
        for attempt in range(WATCHLIST_FETCH_ATTEMPTS):
            async with slot:
                try:
                    data = await asyncio.to_thread(_watchlist_row, symbol, settings, fresh)
                except HTTPException as exc:
                    data = None
                    error = _error_text(exc)
                except Exception as exc:
                    data = None
                    error = str(exc) or error
            if _watchlist_row_usable(data):
                await queue.put({"symbol": symbol, "ok": True, "data": data})
                return
            if attempt < WATCHLIST_FETCH_ATTEMPTS - 1:
                await asyncio.sleep(_watchlist_retry_delay(attempt))
        await queue.put({"symbol": symbol, "ok": False, "error": error})

    async def produce():
        try:
            await asyncio.gather(*(worker(symbol) for symbol in cleaned))
        finally:
            await queue.put(None)

    producer = asyncio.create_task(produce())
    try:
        while True:
            item = await queue.get()
            if item is None:
                break
            yield item
    finally:
        producer.cancel()
        try:
            await producer
        except asyncio.CancelledError:
            pass


@app.post("/api/watchlist")
async def watchlist_batch(body: WatchlistBatch):
    """Refresh many tickers. Each line of the body is one JSON result, as it finishes."""

    settings = _settings_from_request(
        body.min_yield, body.max_per, body.minYield, body.maxPer,
        body.yield_floor, body.grower_floor, body.band_percent, body.average_years, body.cut_lookback_years,
        body.yieldFloor, body.growerFloor, body.bandPercent, body.averageYears, body.cutLookbackYears,
    )

    async def ndjson():
        async for item in iter_watchlist_rows(body.symbols, fresh=body.fresh, settings=settings):
            try:
                yield _json_line(item) + "\n"
            except Exception:
                symbol = item.get("symbol") if isinstance(item, dict) else ""
                yield json.dumps({
                    "symbol": symbol,
                    "ok": False,
                    "error": "Could not read this ticker.",
                }, separators=(",", ":")) + "\n"

    return StreamingResponse(
        ndjson(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _historical_price_sync(symbol: str, date: str):
    dt = datetime.datetime.strptime(date, "%Y-%m-%d")
    end = dt + datetime.timedelta(days=4)

    def load_history():
        return yf.Ticker(symbol).history(
            start=dt.strftime("%Y-%m-%d"),
            end=end.strftime("%Y-%m-%d"),
            interval="1d",
        )

    hist = call_yahoo(load_history)
    if hist is not None and not hist.empty:
        price = round(float(hist["Close"].iloc[0]), 4)
        actual_date = hist.index[0].strftime("%Y-%m-%d")
    else:
        info = cached_info(symbol)
        price = safe_float(info.get("currentPrice") or info.get("regularMarketPrice"))
        actual_date = date
        if price is None:
            raise HTTPException(status_code=404, detail=f"No price data for '{symbol}'")
    info = cached_info(symbol)
    return {
        "symbol": symbol.upper(),
        "date": actual_date,
        "price": price,
        "currency": info.get("currency", "USD"),
    }


@app.get("/api/historical-price")
async def historical_price(symbol: str, date: str):
    try:
        return await asyncio.to_thread(_historical_price_sync, symbol, date)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _historical_yield_sync(symbol: str):
    try:
        info = cached_info(symbol)
        current_yield = dividend_yield_percent(info)

        def load_history():
            return yf.Ticker(symbol).history(period="3y", interval="1mo")

        hist = call_yahoo(load_history)
        if hist is None or hist.empty:
            return {"symbol": symbol.upper(), "avgYield3y": None, "currentYield": current_yield, "context": "unavailable"}

        divs = cached_dividends(symbol)
        current_year = datetime.datetime.now().year
        yearly_yields = []

        for year in range(current_year - 3, current_year):
            year_prices = hist[hist.index.map(lambda ts: ts.year) == year]["Close"]
            if year_prices.empty:
                continue
            avg_price = float(year_prices.mean())
            if avg_price <= 0:
                continue

            annual_div = 0.0
            if divs is not None and len(divs) > 0:
                annual_div = float(divs[divs.index.map(lambda ts: ts.year) == year].sum())

            if annual_div > 0:
                yearly_yields.append((annual_div / avg_price) * 100)

        if not yearly_yields:
            return {"symbol": symbol.upper(), "avgYield3y": None, "currentYield": current_yield, "context": "unavailable"}

        avg_yield_3y = round(sum(yearly_yields) / len(yearly_yields), 2)

        if current_yield is None:
            context = "unavailable"
        elif current_yield > avg_yield_3y * 1.10:
            context = "above_average"
        elif current_yield < avg_yield_3y * 0.90:
            context = "below_average"
        else:
            context = "at_average"

        return {
            "symbol":     symbol.upper(),
            "avgYield3y": avg_yield_3y,
            "currentYield": current_yield,
            "context":    context,
        }
    except Exception:
        return {"symbol": symbol.upper(), "avgYield3y": None, "currentYield": None, "context": "unavailable"}


@app.get("/api/historical-yield")
async def historical_yield_endpoint(symbol: str):
    return await asyncio.to_thread(_historical_yield_sync, symbol)


# Share-count dust below this is treated as zero (float noise, not a real lot).
_SHARE_EPS = 1e-6


def normalize_transactions(transactions) -> list:
    """Return (YYYY-MM-DD, signed shares) pairs. Buys are positive, sells negative.

    A missing side/type is a buy, so portfolio records saved before sales
    existed still work. Non-positive share counts are ignored.
    """
    normalized = []
    if not transactions:
        return normalized
    for item in transactions:
        if not isinstance(item, dict):
            continue
        date_str = str(item.get("date") or "").strip()[:10]
        try:
            datetime.datetime.strptime(date_str, "%Y-%m-%d")
            shares = float(item.get("shares") or 0)
        except (TypeError, ValueError):
            continue
        if shares <= 0:
            continue
        side = str(item.get("side") or item.get("type") or "buy").lower()
        signed = -shares if side in ("sell", "sale") else shares
        normalized.append((date_str, signed))
    return normalized


# A note is shown when either gap is exceeded: more than 1 percentage
# point, or more than 20% of the larger yield. Landing exactly on one
# threshold does not count for that threshold. A gap of exactly 1.0 point
# on a small yield can still qualify through the 20% rule.
YIELD_GAP_ABS_POINTS = 1.0
YIELD_GAP_REL = 0.20

# One payment is a possible special dividend when it is the only payment in
# the trailing window at least this many times the median of the others.
# A repeated higher amount is a raise, not a special.
SPECIAL_DIVIDEND_MULTIPLE = 2.0
TRAILING_WINDOW_DAYS = 365


def empty_yield_summary():
    return {
        "trailingDividendYield": None,
        "yieldComparison": {
            "material": False,
            "direction": None,
            "possibleSpecialDividend": False,
        },
    }


def _dividend_payments(divs):
    """(ex-date, amount) rows from a yfinance dividends series or a mapping.

    Non-positive and non-numeric amounts are skipped. The date is the
    exchange wall-clock ex-date, same rule as the dividend ledger.
    """
    if divs is None:
        return []
    try:
        if len(divs) == 0:
            return []
    except TypeError:
        return []
    items = divs.items() if hasattr(divs, "items") else divs
    payments = []
    for ts, amount in items:
        value = safe_float(amount)
        if value is None or value <= 0:
            continue
        try:
            ex_date = _ex_dividend_date(ts)
        except (TypeError, ValueError):
            continue
        payments.append((ex_date, value))
    return payments


def trailing_window_payments(divs, as_of=None, window_days=TRAILING_WINDOW_DAYS):
    """Payments with an ex-date in (as_of - window_days, as_of].

    A dividend dated exactly `window_days` earlier is outside the window.
    `as_of` defaults to today. This is the trailing 12 months as 365 days,
    not Yahoo's trailingAnnualDividendYield.
    """
    if isinstance(as_of, datetime.datetime):
        as_of = as_of.date()
    as_of = as_of or datetime.date.today()
    start = as_of - datetime.timedelta(days=window_days)
    selected = [
        (ex_date, amount)
        for ex_date, amount in _dividend_payments(divs)
        if start < ex_date <= as_of
    ]
    selected.sort(key=lambda item: item[0])
    return selected


def _same_dividend_amount(amount, other):
    """True when two payments are the same amount, allowing a 1% tick of noise."""
    scale = max(abs(other), abs(amount), 1e-9)
    return abs(amount - other) <= 0.01 * scale


def _amounts_without_dust(amounts):
    """Drop token payments that are tiny beside the regular dividend.

    A 0.005 adjustment next to ordinary payments pulls the baseline down
    and can make a normal larger instalment look like a special. With
    fewer than three payments the list is left as-is, so one regular
    payment plus one much larger one can still be a special.
    """
    if len(amounts) < 3:
        return amounts
    ordered = sorted(amounts)
    upper = ordered[len(ordered) // 2:]
    scale = statistics.median(upper)
    if scale <= 0:
        return amounts
    kept = [amount for amount in amounts if amount >= 0.15 * scale]
    return kept if len(kept) >= 2 else amounts


def possible_special_dividend(payments) -> bool:
    """True when a single trailing-window payment is unusually large.

    The largest amount has to be alone (a repeated new amount is a raise or
    the old rate in a cut) and at least SPECIAL_DIVIDEND_MULTIPLE times the
    median of the other payments. Two payments are enough: one regular and
    one much larger. Tiny payments are ignored when there is a clearer
    regular dividend beside them.
    """
    amounts = _amounts_without_dust([amount for _, amount in payments if amount > 0])
    if len(amounts) < 2:
        return False
    largest = max(amounts)
    peers = [amount for amount in amounts if _same_dividend_amount(amount, largest)]
    if len(peers) != 1:
        return False
    others = [amount for amount in amounts if not _same_dividend_amount(amount, largest)]
    if not others:
        return False
    baseline = statistics.median(others)
    if baseline <= 0:
        return False
    return largest >= SPECIAL_DIVIDEND_MULTIPLE * baseline


# A year-over-year change inside this band is flat. Split-adjusted
# dividends often differ by rounding, and that must not look like a cut
# or a raise. Exactly 1% is still flat.
DIVIDEND_FLAT_BAND = 0.01
# How many complete years back a cut still warns.
RECENT_DIVIDEND_CUT_YEARS = 5
DIVIDEND_CAGR_YEARS = 5

_DIVIDEND_PAID_LABELS = (
    "Common Stock Dividend Paid",
    "Cash Dividends Paid",
    "Common Stock Dividends Paid",
    "Dividends Paid",
)
_FCF_LABELS = ("Free Cash Flow",)
_OPERATING_CASH_LABELS = (
    "Operating Cash Flow",
    "Cash Flow From Continuing Operating Activities",
    "Total Cash From Operating Activities",
)
_CAPEX_LABELS = (
    "Capital Expenditure",
    "Capital Expenditure Reported",
    "Purchase Of PPE",
)
_NET_INCOME_LABELS = (
    "Net Income From Continuing Operations",
    "Net Income",
    "Net Income Common Stockholders",
)
_DEPRECIATION_LABELS = (
    "Depreciation And Amortization",
    "Depreciation Amortization Depletion",
    "Depreciation",
)


def empty_sustainability():
    return {
        "fcfPayout": None,
        "fcfPayoutBasis": None,
        "fcfDeficit": False,
        "yearsDividendPaid": None,
        "yearsDividendRaised": None,
        "dividendCagr5y": None,
        "dividendCutRecent": False,
        "dividendCutYear": None,
        "dividendCutYears": [],
    }


def _column_time(column):
    if hasattr(column, "to_pydatetime"):
        try:
            value = column.to_pydatetime()
            return value.replace(tzinfo=None)
        except Exception:
            pass
    if isinstance(column, datetime.datetime):
        return column.replace(tzinfo=None)
    if isinstance(column, datetime.date):
        return datetime.datetime.combine(column, datetime.time.min)
    try:
        return datetime.datetime.strptime(str(column)[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return datetime.datetime.min


def _statement_columns(frame):
    try:
        columns = list(frame.columns)
    except Exception:
        return []
    return sorted(columns, key=_column_time, reverse=True)


def _statement_value(frame, labels, column):
    if frame is None or getattr(frame, "empty", True):
        return None
    index = getattr(frame, "index", ())
    for label in labels:
        if label not in index:
            continue
        try:
            raw = frame.loc[label, column]
        except Exception:
            continue
        # Duplicate row labels come back as a Series. Use the first number.
        if hasattr(raw, "iloc"):
            candidates = []
            try:
                candidates = [raw.iloc[i] for i in range(len(raw))]
            except Exception:
                candidates = []
        else:
            candidates = [raw]
        for item in candidates:
            value = safe_float(item)
            if value is not None:
                return value
    return None


def _dividends_paid(frame, column):
    value = _statement_value(frame, _DIVIDEND_PAID_LABELS, column)
    if value is None:
        return None
    return abs(value)


def _free_cash_flow(frame, column):
    direct = _statement_value(frame, _FCF_LABELS, column)
    if direct is not None:
        return direct
    operating = _statement_value(frame, _OPERATING_CASH_LABELS, column)
    capex = _statement_value(frame, _CAPEX_LABELS, column)
    if operating is None or capex is None:
        return None
    # Capex is usually a negative outflow. A positive figure is still a cost.
    return operating - abs(capex)


def _ffo_like(frame, column):
    """Simple REIT funds from operations: net income plus depreciation.

    Gains on property sales are not adjusted. On the cash-flow statement
    those lines do not have a reliable sign, and a wrong sign would create
    a false warning. When either input is missing the result is None.
    """
    net = _statement_value(frame, _NET_INCOME_LABELS, column)
    depreciation = _statement_value(frame, _DEPRECIATION_LABELS, column)
    if net is None or depreciation is None:
        return None
    return net + abs(depreciation)


def cash_payout_ratio(dividends_paid, cash_generated):
    """Return (percent or None, deficit).

    deficit is True when dividends were paid and the cash figure is not
    positive. Missing inputs are (None, False) and never raise.
    """
    dividends = safe_float(dividends_paid)
    cash = safe_float(cash_generated)
    if dividends is None or cash is None:
        return None, False
    dividends = abs(dividends)
    if dividends == 0:
        return 0.0, False
    if cash <= 0:
        return None, True
    return round((dividends / cash) * 100, 2), False


def cash_flow_payout(frame, basis):
    """Payout from the latest annual column that has both pieces.

    `basis` is "fcf" or "ffo". A negative cash figure is kept: it is a
    deficit, not a reason to fall back to an older healthy year.
    """
    result = {"fcfPayout": None, "fcfPayoutBasis": basis, "fcfDeficit": False}
    if basis not in ("fcf", "ffo"):
        result["fcfPayoutBasis"] = None
        return result
    if frame is None or getattr(frame, "empty", True):
        return result
    measure = _free_cash_flow if basis == "fcf" else _ffo_like
    for column in _statement_columns(frame):
        dividends = _dividends_paid(frame, column)
        if dividends is None:
            continue
        cash = measure(frame, column)
        if cash is None:
            continue
        payout, deficit = cash_payout_ratio(dividends, cash)
        result["fcfPayout"] = payout
        result["fcfDeficit"] = deficit
        return result
    return result


def _as_of_date(as_of):
    if as_of is None:
        return datetime.date.today()
    if isinstance(as_of, datetime.datetime):
        return as_of.date()
    if isinstance(as_of, datetime.date):
        return as_of
    return datetime.datetime.strptime(str(as_of)[:10], "%Y-%m-%d").date()


# Gap (days) that best matches each payment frequency. Used to tell a
# monthly payer from a quarterly one, and to spot an extra payment that
# sits between two regular dates.
_FREQUENCY_PERIODS = ((12, 30), (4, 91), (2, 182), (1, 365))


def _infer_frequency(gaps):
    """How many regular payments a year, from the gaps between them.

    A special dividend splits one normal gap into two short ones. Those
    short gaps must not make a monthly payer look weekly or a quarterly
    payer look monthly. The closest normal step wins.
    """
    usable = [gap for gap in gaps if gap is not None and gap >= 0]
    if not usable:
        return 1
    median_gap = statistics.median(usable)
    best_freq = 1
    best_key = (-1.0, -10**9)
    for freq, period in _FREQUENCY_PERIODS:
        score = 0.0
        for gap in usable:
            if abs(gap - period) <= period * 0.40:
                score += 2
            elif period >= 60 and abs(gap - period / 2.0) <= period * 0.30:
                score += 1
        key = (score, -abs(period - median_gap))
        if key > best_key:
            best_key = key
            best_freq = freq
    return best_freq


def _period_days(frequency):
    for freq, period in _FREQUENCY_PERIODS:
        if freq == frequency:
            return period
    return 365


def _without_dust(payments):
    """Drop token amounts that are tiny beside the regular dividend.

    A 0.01 adjustment next to a 2.00 dividend must not become the
    year-end rate. With fewer than three payments the list is left
    alone, so one regular payment and one much larger one can still
    be told apart later.
    """
    if len(payments) < 3:
        return payments
    ordered = sorted(amount for _, amount in payments)
    upper = ordered[len(ordered) // 2:]
    scale = statistics.median(upper)
    if scale <= 0:
        return payments
    kept = [item for item in payments if item[1] >= 0.15 * scale]
    return kept if len(kept) >= 2 else payments


def _split_regular_payments(payments):
    """Return (regular payments, typical gap in days).

    An extra payment crammed against the regular date is a special,
    whether it is larger (a supplemental) or smaller (a stub). A repeated
    higher amount is a new regular dividend, not a special. A one-off
    payment at least twice the recent regular amount is a special when
    the next payment goes back to the old amount. Amounts are already
    split-adjusted.
    """
    payments = sorted(_without_dust(list(payments)), key=lambda item: item[0])
    if len(payments) < 2:
        return payments, 365
    gaps = [(payments[i][0] - payments[i - 1][0]).days for i in range(1, len(payments))]
    period = _period_days(_infer_frequency(gaps))
    short = 0.70 * period
    clusters = []
    cluster = [0]
    for index in range(1, len(payments)):
        gap = (payments[index][0] - payments[index - 1][0]).days
        if 0 <= gap < short:
            cluster.append(index)
        else:
            if len(cluster) > 1:
                clusters.append(cluster)
            cluster = [index]
    if len(cluster) > 1:
        clusters.append(cluster)

    in_cluster = {index for group in clusters for index in group}
    special = set()
    for group in clusters:
        before = [payments[index][1] for index in range(group[0]) if index not in special]
        # The recent regular amount, not the median of the whole history.
        # A dividend that has been raised for years would otherwise look
        # nothing like its old payments, and the supplemental would win.
        before = before[-6:]
        if not before:
            before = [payments[index][1] for index in range(len(payments)) if index not in in_cluster]
            before = before[:6]
        baseline = statistics.median(before) if before else statistics.median(payments[index][1] for index in group)
        matched = []
        for index in group:
            amount = payments[index][1]
            # 15% either way is still the regular dividend (a raise or a
            # small cut that happened to fall near another payment). A
            # supplemental like 0.30 beside a 0.25 monthly is outside this.
            if baseline > 0 and 0.85 * baseline <= amount <= 1.15 * baseline:
                matched.append(index)
        if matched:
            for index in group:
                if index not in matched:
                    special.add(index)
            continue
        # Nothing in the cluster looks like the regular dividend. Keep the
        # closest amount and treat the rest as specials.
        keeper = min(group, key=lambda index: abs(payments[index][1] - baseline))
        for index in group:
            if index != keeper:
                special.add(index)
    regular = [payments[index] for index in range(len(payments)) if index not in special]
    return _drop_reverting_spikes(regular), period


def _drop_reverting_spikes(regular):
    """Drop a single payment that is at least twice the recent rate and then reverts.

    The next payment has to come back, so a dividend that really doubles
    and stays there is a raise. The last payment in the history has no
    successor, so it is kept.
    """
    if len(regular) < 3:
        return regular
    drop = set()
    for index in range(len(regular)):
        amount = regular[index][1]
        previous = [regular[other][1] for other in range(max(0, index - 4), index) if other not in drop]
        if not previous:
            continue
        baseline = statistics.median(previous)
        if baseline <= 0 or amount < SPECIAL_DIVIDEND_MULTIPLE * baseline:
            continue
        nxt = None
        for other in range(index + 1, len(regular)):
            if other not in drop:
                nxt = regular[other][1]
                break
        if nxt is None:
            continue
        if nxt < SPECIAL_DIVIDEND_MULTIPLE * baseline and nxt <= baseline * 1.5:
            drop.add(index)
    return [item for index, item in enumerate(regular) if index not in drop]


def _local_frequency(regular, cutoff):
    """Payment frequency from the gaps just before `cutoff`."""
    dates = [ex_date for ex_date, _ in regular if ex_date <= cutoff]
    if len(dates) < 2:
        return 1
    gaps = [(dates[index] - dates[index - 1]).days for index in range(1, len(dates))]
    return _infer_frequency(gaps[-4:])


def _rate_at_year_end(regular, year):
    """Annualized regular dividend as of the end of `year`.

    One full cycle of regular payments on or before 31 Dec: the last 12
    for a monthly payer, the last 4 for a quarterly payer, and so on.
    When every payment in that cycle is the same amount, this is the
    year-end rate times the frequency. A December payment that is dated
    in January still sits in the cycle of the following year, and the
    year it left keeps a full cycle by reaching back one payment. It is
    not an 11-payment year and a 13-payment year.
    """
    cutoff = datetime.date(year, 12, 31)
    prior = [(ex_date, amount) for ex_date, amount in regular if ex_date <= cutoff]
    if not prior:
        return None
    frequency = _local_frequency(regular, cutoff)
    tail = prior[-frequency:]
    if len(tail) < frequency:
        return prior[-1][1] * frequency
    return sum(amount for _, amount in tail)


def _years_touched(payments, as_of, period_days):
    """Calendar years through the last complete year that count as paid.

    A payment dated in the year counts. So does a year the ex-date merely
    stepped across, when the gap from the previous payment to the next one
    is still a normal interval (an annual dividend moving from late
    December to early January). A gap of more than one and a half
    intervals is a year that was actually skipped.
    """
    latest = as_of.year - 1
    dated = sorted((ex_date, amount) for ex_date, amount in payments if amount > 0 and ex_date <= as_of)
    years = {ex_date.year for ex_date, _ in dated if ex_date.year <= latest}
    limit = max(period_days, 1) * 1.5
    for index in range(1, len(dated)):
        gap = (dated[index][0] - dated[index - 1][0]).days
        if gap > limit:
            continue
        year = dated[index - 1][0].year + 1
        while year < dated[index][0].year and year <= latest:
            years.add(year)
            year += 1
    return years


def _rates_by_year(divs, as_of):
    """Map each complete year that has a regular payment to its year-end rate."""
    as_of = _as_of_date(as_of)
    payments = [item for item in _dividend_payments(divs) if item[0] <= as_of]
    regular, _period = _split_regular_payments(payments)
    latest = as_of.year - 1
    rates = {}
    years = {ex_date.year for ex_date, _ in regular if ex_date.year <= latest}
    for year in years:
        rate = _rate_at_year_end(regular, year)
        if rate is not None and rate > 0:
            rates[year] = rate
    return rates


def _annual_dividends(divs, as_of):
    """Per complete year: cash paid (specials included) and the regular rate.

    `regular` is the year-end annualized rate, not the sum of the payments
    whose ex-dates happened to fall in that calendar year.
    """
    as_of = _as_of_date(as_of)
    payments = [item for item in _dividend_payments(divs) if item[0] <= as_of and item[0].year < as_of.year]
    paid = {}
    for ex_date, amount in payments:
        paid[ex_date.year] = paid.get(ex_date.year, 0.0) + amount
    rates = _rates_by_year(divs, as_of)
    annual = {}
    for year in set(paid) | set(rates):
        annual[year] = {
            "paid": paid.get(year, 0.0),
            "regular": rates.get(year, 0.0),
        }
    return annual


def _dividend_direction(current, previous):
    current = safe_float(current)
    previous = safe_float(previous)
    if current is None or previous is None or previous <= 0:
        return "unknown"
    ratio = current / previous
    if ratio > 1 + DIVIDEND_FLAT_BAND:
        return "raised"
    if ratio < 1 - DIVIDEND_FLAT_BAND:
        return "cut"
    return "flat"


def _unknown_dividend_history():
    return {
        "yearsDividendPaid": None,
        "yearsDividendRaised": None,
        "dividendCagr5y": None,
        "dividendCutRecent": False,
        "dividendCutYear": None,
        "dividendCutYears": [],
    }


def dividend_history_metrics(divs, as_of=None, lookback_years=None):
    """Consecutive years paid, consecutive years raised, and 5-year CAGR.

    Counts end at the last complete calendar year. `divs` of None means
    the history could not be read: every figure is n/a and nothing warns.
    An empty history is a real zero. Raises, cuts and the CAGR use the
    regular dividend at each year end (one full payment cycle), not the
    sum of the ex-dates that fell in the calendar year. A cut is a drop
    of more than 1% in one of the last five complete years, or a stop:
    the dividend was paid and then the latest complete years are empty.
    A hole with payments on both sides is not a cut, and years before
    the history starts are not cuts either.
    """
    if divs is None:
        return _unknown_dividend_history()
    try:
        as_of = _as_of_date(as_of)
        payments = [item for item in _dividend_payments(divs) if item[0] <= as_of]
        _regular, period = _split_regular_payments(payments)
        paid_set = _years_touched(payments, as_of, period)
        rates = _rates_by_year(divs, as_of)
    except Exception:
        return _unknown_dividend_history()

    latest = as_of.year - 1
    paid_years = 0
    year = latest
    while paid_years < 120 and year in paid_set:
        paid_years += 1
        year -= 1

    raised_years = 0
    year = latest
    while raised_years < 120:
        if year not in rates or (year - 1) not in rates:
            break
        if _dividend_direction(rates[year], rates[year - 1]) != "raised":
            break
        raised_years += 1
        year -= 1

    # The boolean still means "a cut inside the lookback" (5 years unless
    # the caller asks for another window). The year list covers a longer
    # scan so the page can apply a different lookback without a new fetch.
    lookback = RECENT_DIVIDEND_CUT_YEARS if lookback_years is None else max(1, int(lookback_years))
    scan = max(lookback, DIVIDEND_CUT_SCAN_YEARS)
    cut_years = []
    oldest = min(paid_set) if paid_set else None
    for offset in range(scan):
        year = latest - offset
        if oldest is None or year < oldest:
            continue
        detected = False
        if year in rates and (year - 1) in rates:
            if _dividend_direction(rates[year], rates[year - 1]) == "cut":
                detected = True
        elif year not in paid_set and (year - 1) in paid_set:
            # An empty year with payments on both sides can be a hole in the
            # history, so it is not a cut. A stop is an empty year at the end,
            # after a year that was paid.
            later_paid = False
            for earlier in range(offset):
                if (latest - earlier) in paid_set:
                    later_paid = True
                    break
            if not later_paid:
                detected = True
        if detected:
            cut_years.append(year)

    in_window = [year for year in cut_years if year >= latest - lookback + 1]
    cut = bool(in_window)
    cut_year = max(in_window) if in_window else None

    cagr = None
    end = rates.get(latest)
    start = rates.get(latest - DIVIDEND_CAGR_YEARS)
    if end and start and start > 0 and end > 0:
        growth = (end / start) ** (1.0 / DIVIDEND_CAGR_YEARS) - 1.0
        cagr = round(growth * 100, 2)

    return {
        "yearsDividendPaid": paid_years,
        "yearsDividendRaised": raised_years,
        "dividendCagr5y": cagr,
        "dividendCutRecent": cut,
        "dividendCutYear": cut_year,
        "dividendCutYears": cut_years,
    }


_EPS_LABELS = ("Diluted EPS", "Basic EPS")
_EPS_NET_INCOME_LABELS = (
    "Net Income Common Stockholders",
    "Net Income",
    "Net Income From Continuing Operations",
)
_EPS_SHARES_LABELS = (
    "Diluted Average Shares",
    "Basic Average Shares",
    "Ordinary Shares Number",
)


def _shares_by_year(*frames):
    """Share count by fiscal year, from the income statement or the balance sheet.

    Some companies, including insurers, publish net income without an EPS line.
    The share count is then on the balance sheet.
    """
    found = {}
    labels = _EPS_SHARES_LABELS + ("Share Issued",)
    for frame in frames:
        if frame is None or getattr(frame, "empty", True):
            continue
        for column in _statement_columns(frame):
            when = _column_time(column)
            if when == datetime.datetime.min or when.year in found:
                continue
            for label in labels:
                candidate = _statement_value(frame, (label,), column)
                if candidate is not None and candidate > 0:
                    found[when.year] = candidate
                    break
    return found


def annual_eps_points(frame, shares_frame=None):
    """Fiscal-year EPS from an income statement. Empty when the frame is missing.

    Prefer the EPS line. Otherwise net income divided by the share count for
    that year. The share count may be on the income statement or the balance
    sheet. Negative EPS is kept so the caller can see the year and skip it.
    """
    points = []
    if frame is None or getattr(frame, "empty", True):
        return points
    shares = _shares_by_year(frame, shares_frame)
    for column in _statement_columns(frame):
        when = _column_time(column)
        if when == datetime.datetime.min:
            continue
        eps = None
        for label in _EPS_LABELS:
            eps = _statement_value(frame, (label,), column)
            if eps is not None:
                break
        if eps is None:
            net = None
            for label in _EPS_NET_INCOME_LABELS:
                net = _statement_value(frame, (label,), column)
                if net is not None:
                    break
            count = shares.get(when.year)
            if net is not None and count:
                eps = net / count
        if eps is None:
            continue
        points.append({"date": when.date().isoformat(), "eps": float(eps)})
    return points


def assemble_sustainability(sector, industry, divs, cashflow):
    """History metrics plus the sector-aware cash payout. Never raises."""
    block = empty_sustainability()
    try:
        block.update(dividend_history_metrics(divs))
    except Exception:
        pass
    try:
        basis = cash_payout_basis(sector, industry)
    except Exception:
        basis = "fcf"
    block["fcfPayoutBasis"] = basis
    if basis == "skipped":
        block["fcfPayout"] = None
        block["fcfDeficit"] = False
        return block
    try:
        parsed = cash_flow_payout(cashflow, basis)
    except Exception:
        return block
    block["fcfPayout"] = parsed.get("fcfPayout")
    block["fcfDeficit"] = parsed.get("fcfDeficit") is True
    if parsed.get("fcfPayoutBasis"):
        block["fcfPayoutBasis"] = parsed["fcfPayoutBasis"]
    return block


def yields_differ_materially(forward_yield, trailing_yield) -> bool:
    """True when the two yields are far enough apart to be worth a note.

    Either gap qualifies: more than YIELD_GAP_ABS_POINTS (1 percentage
    point), or more than YIELD_GAP_REL (20%) of the larger yield. Exactly
    1.0 point does not by itself qualify, and exactly 20% does not either,
    but a 1.0 point gap on a yield below 5% still qualifies on the relative
    rule. A missing yield never qualifies.
    """
    forward = safe_float(forward_yield)
    trailing = safe_float(trailing_yield)
    if forward is None or trailing is None:
        return False
    diff = abs(forward - trailing)
    larger = max(abs(forward), abs(trailing))
    if larger <= 0:
        return False
    return diff > YIELD_GAP_ABS_POINTS or (diff / larger) > YIELD_GAP_REL


def summarize_dividend_yields(divs, current_price, forward_yield, as_of=None) -> dict:
    """Trailing yield from dividend history, plus the gap versus forward.

    Trailing yield = sum of dividends with ex-dates in the last 365 days
    / current price * 100. None when that sum is empty or the price is
    missing. `forward_yield` is the figure already shown today
    (dividendRate / price). Scoring does not read this result.
    """
    summary = empty_yield_summary()
    payments = trailing_window_payments(divs, as_of=as_of)
    price = safe_float(current_price)
    if payments and price is not None and price > 0:
        total = sum(amount for _, amount in payments)
        summary["trailingDividendYield"] = round((total / price) * 100, 2)
    trailing = summary["trailingDividendYield"]
    forward = safe_float(forward_yield)
    material = yields_differ_materially(forward, trailing)
    direction = None
    if material:
        direction = "forward_higher" if forward > trailing else "trailing_higher"
    summary["yieldComparison"] = {
        "material": material,
        "direction": direction,
        "possibleSpecialDividend": possible_special_dividend(payments),
    }
    return summary


def _ex_dividend_date(ts):
    """Calendar date of a yfinance dividend timestamp.

    Ticker.dividends is indexed by the ex-dividend date (market open in the
    exchange timezone, e.g. 09:30 America/New_York). Use that wall-clock date,
    not a UTC conversion.
    """
    if isinstance(ts, datetime.datetime):
        return ts.date()
    if isinstance(ts, datetime.date):
        return ts
    if hasattr(ts, "date"):
        return ts.date()
    return datetime.datetime.strptime(str(ts)[:10], "%Y-%m-%d").date()


def shares_held_before_ex_date(transactions, ex_date) -> float:
    """Shares eligible for the dividend whose ex-dividend date is ex_date.

    You receive a dividend only if you held the shares before the ex-dividend
    date. A purchase on the ex-date does not qualify. A sale on the ex-date
    still does, because those shares were held at the start of that day.
    """
    ex_str = _ex_dividend_date(ex_date).isoformat()
    total = 0.0
    for date_str, signed in transactions:
        if date_str < ex_str:
            total += signed
    return total if total > _SHARE_EPS else 0.0


# Same window the income plan uses when it copies an announced ex-to-pay gap
# onto later projected payments. A wider gap is a different dividend, not a lag.
_PAY_LAG_MAX_DAYS = 60


def ex_to_pay_lag_days(ex_date, pay_date):
    """Days from the ex-date to the pay date, when that gap is reusable.

    Zero is a same-day payment. A gap longer than `_PAY_LAG_MAX_DAYS` is not
    the usual ex-to-pay lag, so callers must not reuse it.
    """
    if not isinstance(ex_date, datetime.date) or not isinstance(pay_date, datetime.date):
        return None
    if isinstance(ex_date, datetime.datetime):
        ex_date = ex_date.date()
    if isinstance(pay_date, datetime.datetime):
        pay_date = pay_date.date()
    lag = (pay_date - ex_date).days
    if 0 <= lag <= _PAY_LAG_MAX_DAYS:
        return lag
    return None


def _coerce_optional_date(value):
    """Calendar date from a Yahoo field, an ISO string, or a date. None if blank."""
    if value is None or value == "":
        return None
    try:
        return _coerce_market_date(value)
    except Exception:
        return None


def pay_date_for_ex(ex_date, announced_ex, announced_pay, latest=False):
    """(pay date, estimated) for one ex-dividend date.

    The published pay date is used when it belongs to this ex-date: the
    announced ex-date is this one, or this is the latest dividend and the
    published pay date still falls before the next announced ex-date. Every
    other payment is the ex-date plus that ticker's current ex-to-pay lag,
    and that date is estimated. Without a published pair there is no lag.
    """
    if isinstance(ex_date, datetime.datetime):
        ex_date = ex_date.date()
    if not isinstance(ex_date, datetime.date):
        return None, False
    announced_ex = _coerce_optional_date(announced_ex)
    announced_pay = _coerce_optional_date(announced_pay)
    if announced_ex is not None and announced_pay is not None and announced_pay < announced_ex:
        # The pay date is not for the future ex-date. It can still be the
        # cash date of the dividend that has already gone ex.
        if (
            latest
            and announced_pay >= ex_date
            and ex_to_pay_lag_days(ex_date, announced_pay) is not None
        ):
            return announced_pay, False
        announced_pay = None
    if (
        announced_ex is not None
        and announced_pay is not None
        and announced_ex == ex_date
        and ex_to_pay_lag_days(ex_date, announced_pay) is not None
    ):
        return announced_pay, False
    if (
        latest
        and announced_ex is None
        and announced_pay is not None
        and ex_to_pay_lag_days(ex_date, announced_pay) is not None
    ):
        return announced_pay, False
    lag = ex_to_pay_lag_days(announced_ex, announced_pay)
    if lag is None:
        return None, False
    return ex_date + datetime.timedelta(days=lag), True


def dividend_cash_status(ex_date, pay_date, today) -> str:
    """Received only once the pay date has arrived. Pending until that day.

    `today` is a calendar date, compared as a date so a UTC timestamp cannot
    move the boundary. An unknown pay date does not invent a future cash
    date: a past ex-date stays received, which is the old behaviour when
    Yahoo publishes no pay date.
    """
    as_of = _as_of_date(today)
    if isinstance(ex_date, datetime.datetime):
        ex_date = ex_date.date()
    if isinstance(pay_date, datetime.datetime):
        pay_date = pay_date.date()
    if isinstance(pay_date, datetime.date):
        return "received" if pay_date <= as_of else "pending"
    if isinstance(ex_date, datetime.date) and ex_date <= as_of:
        return "received"
    return "pending"


def calculate_dividends_received(divs, transactions, announced_ex=None, announced_pay=None, today=None) -> list:
    """Per-payment amounts using shares held before each ex-dividend date.

    `date` stays the ex-dividend date. `payDate` is when the cash is due.
    Status is received only when that pay date is on or before `today`.
    """
    if divs is None or len(divs) == 0:
        return []
    items = divs.items() if hasattr(divs, "items") else divs
    eligible = []
    for ts, amount_per_share in items:
        held = shares_held_before_ex_date(transactions, ts)
        if held <= _SHARE_EPS:
            continue
        per_share = safe_float(amount_per_share)
        if per_share is None or per_share <= 0:
            continue
        try:
            ex_date = _ex_dividend_date(ts)
        except (TypeError, ValueError):
            continue
        eligible.append((ex_date, per_share, held))
    if not eligible:
        return []
    as_of = _as_of_date(today) if today is not None else datetime.date.today()
    latest_ex = max(ex_date for ex_date, _per_share, _held in eligible)
    result = []
    for ex_date, per_share, held in eligible:
        pay_date, estimated = pay_date_for_ex(
            ex_date,
            announced_ex,
            announced_pay,
            latest=(ex_date == latest_ex),
        )
        result.append({
            "date": ex_date.strftime("%Y-%m-%d"),
            "exDate": ex_date.strftime("%Y-%m-%d"),
            "payDate": pay_date.isoformat() if isinstance(pay_date, datetime.date) else None,
            "payDateEstimated": bool(estimated) if isinstance(pay_date, datetime.date) else False,
            "amountPerShare": round(per_share, 4),
            "shares": round(held, 4),
            "totalAmount": round(per_share * held, 2),
            "status": dividend_cash_status(ex_date, pay_date, as_of),
        })
    return result


def _empty_dividends_received(symbol):
    return {
        "symbol": str(symbol or "").upper(),
        "dividends": [],
        "totalReceived": 0.0,
        "totalPending": 0.0,
        "currency": "USD",
    }


def _calendar_pay_date(value):
    """Pay date from Yahoo's calendar Dividend Date, including a one-item list."""
    found = _coerce_optional_date(value)
    if found is not None:
        return found
    if isinstance(value, (list, tuple)):
        for item in value:
            found = _calendar_pay_date(item)
            if found is not None:
                return found
        return None
    text = str(value or "")
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        try:
            return datetime.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    match = re.search(r"datetime\.date\((\d{4}),\s*(\d{1,2}),\s*(\d{1,2})\)", text)
    if not match:
        return None
    try:
        return datetime.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


@app.get("/api/dividends-received")
async def dividends_received_endpoint(
    symbol: str,
    transactions: str = "",
    from_date: str = "",
    shares: float = 0,
    today: str = "",
):
    """Dividends for one symbol, received only once the pay date has arrived.

    `transactions` is a JSON list of {date, shares, side} with side "buy" or
    "sell". Eligibility is still the shares held before each ex-dividend
    date. `today` is the caller's local calendar date (YYYY-MM-DD). The
    published pay date comes from info.dividendDate, or from the cached
    calendar Dividend Date when info has none. `totalReceived` excludes
    payments whose pay date is still ahead.
    """
    try:
        parsed = []
        if transactions:
            loaded = json.loads(transactions)
            if isinstance(loaded, list):
                parsed = loaded
        elif from_date and shares > 0:
            parsed = [{"date": from_date, "shares": shares, "side": "buy"}]

        normalized = normalize_transactions(parsed)
        if not normalized:
            return _empty_dividends_received(symbol)

        def load_inputs():
            info = cached_info(symbol) or {}
            divs = cached_dividends(symbol)
            # info already carries dividendDate. The calendar is a second
            # Yahoo call, so it runs only when that field is missing.
            calendar_pay = None
            if not isinstance(info, dict) or _coerce_optional_date(info.get("dividendDate")) is None:
                try:
                    calendar_pay = cached_dividend_date(symbol)
                except Exception:
                    calendar_pay = None
            return info, divs, calendar_pay

        info, divs, calendar_pay = await asyncio.to_thread(load_inputs)
        currency = info.get("currency", "USD") if isinstance(info, dict) else "USD"
        if not isinstance(currency, str) or not currency.strip():
            currency = "USD"
        announced_ex = _coerce_optional_date(info.get("exDividendDate")) if isinstance(info, dict) else None
        announced_pay = _coerce_optional_date(info.get("dividendDate")) if isinstance(info, dict) else None
        if announced_pay is None:
            announced_pay = _calendar_pay_date(calendar_pay)
        as_of = None
        if str(today or "").strip():
            try:
                as_of = _as_of_date(today)
            except (TypeError, ValueError):
                as_of = None
        result_divs = calculate_dividends_received(
            divs,
            normalized,
            announced_ex=announced_ex,
            announced_pay=announced_pay,
            today=as_of,
        )
        for row in result_divs:
            row["currency"] = currency
        received = [row for row in result_divs if row.get("status") == "received"]
        pending = [row for row in result_divs if row.get("status") == "pending"]
        return {
            "symbol": symbol.upper(),
            "dividends": result_divs,
            "totalReceived": round(sum(row["totalAmount"] for row in received), 2),
            "totalPending": round(sum(row["totalAmount"] for row in pending), 2),
            "currency": currency,
        }
    except Exception:
        return _empty_dividends_received(symbol)


# Quote currencies Yahoo prices in a minor unit. The dividendRate field on
# those listings is usually in the major unit (pounds, not pence), while the
# dividend history follows the quote. The scale converts one major unit into
# quote units, and one quote unit into AUD is the major pair divided by it.
_MINOR_QUOTE_UNITS = {
    "GBp": ("GBP", 100),
    "GBX": ("GBP", 100),
    "ZAc": ("ZAR", 100),
    "ZAC": ("ZAR", 100),
}

# Months between payments for the frequencies the history logic already names.
_PAYMENT_MONTH_STEP = {12: 1, 4: 3, 2: 6, 1: 12}

# A published ex-date this close to a projected one is the same payment.
_ANNOUNCED_SNAP_DAYS = 45
# A payment older than this is not a forward dividend. Fifteen months still
# covers a late annual payment, and drops a cycle that ended years ago.
FORWARD_HISTORY_MONTHS = 15


def empty_income_plan(info=None):
    """Income plan with nothing known yet. Price and currency are kept when present."""
    currency = None
    price = None
    if isinstance(info, dict):
        raw_currency = info.get("currency")
        currency = raw_currency if isinstance(raw_currency, str) and raw_currency.strip() else None
        price = safe_float(info.get("currentPrice") or info.get("regularMarketPrice"))
    return {
        "currency": currency,
        "price": price,
        "annualDividendPerShare": None,
        "frequency": None,
        "months": [],
        "payments": [],
    }


def major_currency(currency):
    """(ISO code Yahoo's FX pair uses, quote units per one major unit).

    AUD stays AUD. GBp is GBP with 100 pence to the pound. An unknown code
    is used as-is, uppercased, with a scale of 1.
    """
    code = str(currency or "").strip()
    if not code:
        return None, 1
    if code.upper() == "AUD":
        return "AUD", 1
    mapped = _MINOR_QUOTE_UNITS.get(code)
    if mapped:
        return mapped
    return code.upper(), 1


def quote_to_aud_rate(currency, pair_rates):
    """AUD for one unit of the stock's quote currency.

    `pair_rates` maps a major code to the AUD pair (GBP → AUD per pound).
    A missing or non-positive pair is None. AUD is 1 and does not need a pair.
    """
    major, scale = major_currency(currency)
    if major is None or scale <= 0:
        return None
    if major == "AUD":
        return 1.0 / scale
    if not isinstance(pair_rates, dict):
        return None
    rate = safe_float(pair_rates.get(major))
    if rate is None or rate <= 0:
        return None
    return rate / scale


def scale_by_shares(amount_per_share, shares):
    """Amount for a holding. None when the amount or the share count is unusable."""
    amount = safe_float(amount_per_share)
    qty = safe_float(shares)
    if amount is None or qty is None or amount < 0 or qty <= 0:
        return None
    return amount * qty


def convert_money(amount, rate):
    """Convert `amount` at `rate`. None when either side is missing."""
    value = safe_float(amount)
    fx = safe_float(rate)
    if value is None or fx is None or fx <= 0:
        return None
    return value * fx


def yield_on_value(annual_income, market_value):
    """Annual income as a percent of market value. None when value is missing."""
    income = safe_float(annual_income)
    value = safe_float(market_value)
    if income is None or value is None or value <= 0:
        return None
    return (income / value) * 100.0


BASE_CURRENCIES = ("EUR", "AUD", "USD", "GBP")


def normalize_base_currency(quote):
    """One of the currencies the app totals in. Anything else stays on AUD."""
    code = str(quote or "").strip().upper()
    if code in BASE_CURRENCIES:
        return code
    return "AUD"


def rates_for(currencies, quote="AUD", fresh=False):
    """`quote` per one unit of each currency, via the AUD pairs already cached.

    EUR per dollar is the dollar's AUD pair divided by the euro's AUD pair.
    The base currency itself is 1, and a pence quote of a pound base is 0.01.
    A pair that Yahoo does not return is listed in `missing` and left out.
    """
    base = normalize_base_currency(quote)
    codes = []
    seen = set()
    for raw in currencies or []:
        code = str(raw or "").strip()
        if not code or code in seen:
            continue
        seen.add(code)
        codes.append(code)
    if base == "AUD":
        return aud_rates_for(codes, fresh=fresh)

    foreign = []
    for code in codes:
        major, _scale = major_currency(code)
        if major and major != base:
            foreign.append(code)
    asked = list(foreign)
    if foreign and base not in asked:
        asked.append(base)
    try:
        aud = aud_rates_for(asked, fresh=fresh) if asked else {"rates": {}}
    except Exception:
        aud = {"rates": {}}
    aud_rates = aud.get("rates") if isinstance(aud, dict) else {}
    if not isinstance(aud_rates, dict):
        aud_rates = {}
    base_aud = safe_float(aud_rates.get(base))
    rates = {}
    missing = []
    for code in codes:
        major, scale = major_currency(code)
        if major == base and scale > 0:
            rates[code] = 1.0 / scale
            continue
        src = safe_float(aud_rates.get(code))
        if src is None or base_aud is None or base_aud <= 0 or src <= 0:
            missing.append(code)
        else:
            rates[code] = src / base_aud
    return {"quote": base, "rates": rates, "missing": missing}


def aud_rates_for(currencies, fresh=False):
    """AUD rate for each quote currency. Missing pairs are listed, not invented.

    One download covers every major currency that is not already in the short
    FX cache. AUD is 1. GBp is the pound pair divided by 100, so a price in
    pence multiplies straight through.
    """
    codes = []
    seen = set()
    for raw in currencies or []:
        code = str(raw or "").strip()
        if not code or code in seen:
            continue
        seen.add(code)
        codes.append(code)
    majors = []
    for code in codes:
        major, _scale = major_currency(code)
        if major and major != "AUD":
            majors.append(major)
    try:
        pairs = cached_fx_pairs(majors, fresh=fresh)
    except Exception:
        pairs = {}
    if not isinstance(pairs, dict):
        pairs = {}
    rates = {}
    missing = []
    for code in codes:
        rate = quote_to_aud_rate(code, pairs)
        if rate is None:
            missing.append(code)
        else:
            rates[code] = rate
    return {"quote": "AUD", "rates": rates, "missing": missing}


def _add_months(day, months):
    """Calendar date `months` ahead, clamped to the last day of the target month."""
    import calendar as calendar_mod
    month_index = day.month - 1 + int(months)
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    last = calendar_mod.monthrange(year, month)[1]
    return datetime.date(year, month, min(day.day, last))


def _month_key(day):
    return f"{day.year:04d}-{day.month:02d}"


def calendar_months(as_of=None, count=12):
    """The next `count` calendar months, starting with the month of `as_of`."""
    as_of = _as_of_date(as_of)
    count = 12 if count is None else int(count)
    if count < 1:
        count = 1
    first = as_of.replace(day=1)
    return [_month_key(_add_months(first, offset)) for offset in range(count)]


def _coerce_market_date(value):
    """A Yahoo date field as a calendar date. Unix seconds are read in UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    number = safe_float(value)
    if number is not None and number > 10_000_000:
        try:
            return datetime.datetime.fromtimestamp(number, datetime.timezone.utc).date()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "nat"}:
        return None
    try:
        return datetime.datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _quoted_yield_percent(info):
    """The yield Yahoo published, as a percent. Independent of dividendRate / price."""
    if not isinstance(info, dict):
        return None
    raw = safe_float(info.get("dividendYield"))
    if raw is None or raw <= 0 or raw > 30:
        return None
    if raw < 0.50:
        return raw * 100.0
    return raw


def _rate_is_major_unit(currency, rate, cycle_annual, info):
    """True when dividendRate is in pounds (or rand) on a pence (or cents) quote.

    The dividend history is in the quote currency. When that annualised total
    is about 100 times dividendRate, the rate is in the major unit. The
    published yield is the other check, for a listing with no history yet.
    """
    _major, scale = major_currency(currency)
    if scale <= 1 or rate is None or rate <= 0:
        return False
    if cycle_annual and cycle_annual > 0 and cycle_annual / rate >= 20:
        return True
    price = None
    if isinstance(info, dict):
        price = safe_float(info.get("currentPrice") or info.get("regularMarketPrice"))
    quoted = _quoted_yield_percent(info)
    if price and price > 0 and quoted and quoted > 0:
        implied = rate / price * 100.0
        if implied > 0 and quoted / implied >= 20:
            return True
    return False


def _frequency_hint(annual, last_amount):
    """Payments per year implied by the forward rate and the last payment.

    Used only when the history is too short for the gap logic. Within 20% of
    1, 2, 4 or 12. Anything else is unknown.
    """
    annual = safe_float(annual)
    last_amount = safe_float(last_amount)
    if annual is None or last_amount is None or annual <= 0 or last_amount <= 0:
        return None
    ratio = annual / last_amount
    best = None
    best_error = None
    for frequency in (1, 2, 4, 12):
        error = abs(ratio - frequency) / frequency
        if error <= 0.20 and (best_error is None or error < best_error):
            best = frequency
            best_error = error
    return best


def _cycle_annual(past_amounts, frequency):
    if not past_amounts:
        return None
    if frequency and len(past_amounts) >= frequency:
        return sum(past_amounts[-frequency:])
    if frequency:
        return past_amounts[-1] * frequency
    return past_amounts[-1]


def _forward_annual(info, cycle_annual, currency):
    """Forward annual dividend per share, in the quote currency."""
    rate = safe_float(info.get("dividendRate")) if isinstance(info, dict) else None
    if rate is None or rate <= 0:
        if cycle_annual and cycle_annual > 0:
            return cycle_annual
        return None
    if _rate_is_major_unit(currency, rate, cycle_annual, info):
        _major, scale = major_currency(currency)
        rate = rate * scale
    return rate


def _resolved_frequency(regular, as_of, annual, latest_amount):
    """Payments per year from the recent gaps, then from the forward rate."""
    past = [ex_date for ex_date, _amount in regular if ex_date <= as_of]
    if len(past) >= 2:
        return _local_frequency(regular, as_of)
    if len(regular) >= 2:
        gaps = [(regular[index][0] - regular[index - 1][0]).days for index in range(1, len(regular))]
        return _infer_frequency(gaps)
    hinted = _frequency_hint(annual, latest_amount)
    if hinted:
        return hinted
    if past or regular:
        return 1
    return None


def _amounts_for_cycle(past, frequency, annual):
    """(amount by calendar month, flat amount).

    A flat dividend uses the forward rate split evenly, so a raise applies
    to every payment that has not happened yet. Two unequal payments a half
    year apart keep that interim and final, scaled to the forward annual
    total, and each stays on its own month.
    """
    each = None
    if annual and frequency and annual > 0:
        each = annual / frequency
    elif past and past[-1][1] > 0:
        each = past[-1][1]
    if frequency == 2 and len(past) >= 2:
        older_date, older = past[-2]
        _newer_date, newer = past[-1]
        scale = max(abs(older), abs(newer), 0.0)
        if scale > 0 and abs(newer - older) / scale > 0.15:
            if annual and (older + newer) > 0:
                weight = annual / (older + newer)
                older *= weight
                newer *= weight
            return {
                past[-2][0].month: older,
                past[-1][0].month: newer,
            }, None
    return {}, each


def _projected_dates(past, frequency, as_of, window):
    """Future ex-dates on the recent cadence that fall in `window`.

    A full cycle repeats each payment's month and day, so a March final
    stays on its own day instead of drifting off the latest interim. A
    shorter history steps forward from the last ex-date. A cycle that has
    already been missed by more than one interval is not extended.
    """
    step = _PAYMENT_MONTH_STEP.get(frequency)
    if not past or step is None or not window:
        return []
    anchor = past[-1][0]
    period = _period_days(frequency)
    if (as_of - anchor).days > period * 1.5 + 45:
        return []
    window_set = set(window)
    dates = []
    if len(past) >= frequency:
        import calendar as calendar_mod
        cycle = past[-frequency:]
        for year in range(as_of.year, as_of.year + 3):
            for ex_date, _amount in cycle:
                last_day = calendar_mod.monthrange(year, ex_date.month)[1]
                cursor = datetime.date(year, ex_date.month, min(ex_date.day, last_day))
                if cursor < as_of:
                    continue
                if _month_key(cursor) not in window_set:
                    continue
                dates.append(cursor)
    else:
        for step_count in range(1, 36):
            cursor = _add_months(anchor, step * step_count)
            if cursor < as_of:
                continue
            if _month_key(cursor) not in window_set:
                break
            dates.append(cursor)
    return sorted(set(dates))


def _recent_dividend_payments(payments, as_of, months=FORWARD_HISTORY_MONTHS):
    """Payments whose ex-date is not more than `months` before `as_of`.

    A future ex-date is kept. The cutoff day itself is kept. Older payments
    must not become the forward rate or the calendar when Yahoo has no rate.
    """
    cutoff = _add_months(as_of, -int(months))
    return [item for item in payments if item[0] >= cutoff]


def _build_income_plan(info, divs, as_of, month_count):
    plan = empty_income_plan(info)
    window = calendar_months(as_of, month_count)
    plan["months"] = window
    try:
        payments = [item for item in _dividend_payments(divs) if item[1] > 0]
        payments = _recent_dividend_payments(payments, as_of)
        regular, _period = _split_regular_payments(payments)
    except Exception:
        # A history that cannot be read still leaves the forward rate usable.
        payments = []
        regular = []
    regular = sorted(regular, key=lambda item: item[0])
    past = [item for item in regular if item[0] <= as_of]
    past_amounts = [amount for _ex_date, amount in past]
    latest_amount = past_amounts[-1] if past_amounts else None
    currency = plan["currency"]
    # Frequency from dates first, so the cycle total used to read dividendRate
    # is in the quote currency. A one-payment history falls through to the rate.
    frequency = None
    if len(past) >= 2:
        frequency = _local_frequency(regular, as_of)
    elif len(regular) >= 2:
        gaps = [(regular[index][0] - regular[index - 1][0]).days for index in range(1, len(regular))]
        frequency = _infer_frequency(gaps)
    annual = _forward_annual(info, _cycle_annual(past_amounts, frequency), currency)
    if frequency is None:
        frequency = _resolved_frequency(regular, as_of, annual, latest_amount)
        if frequency and (annual is None or annual <= 0):
            annual = _forward_annual(info, _cycle_annual(past_amounts, frequency), currency)
    if annual is not None and annual > 0:
        plan["annualDividendPerShare"] = round(annual, 6)
    else:
        annual = None
    if frequency in _PAYMENT_MONTH_STEP:
        plan["frequency"] = frequency
    else:
        frequency = None

    dates = _projected_dates(past, frequency, as_of, window) if frequency else []
    announced = _coerce_market_date(info.get("exDividendDate")) if isinstance(info, dict) else None
    pay_date = _coerce_market_date(info.get("dividendDate")) if isinstance(info, dict) else None
    if pay_date is not None and announced is not None and pay_date < announced:
        pay_date = None
    # Going ex is not the same as being paid. Keep an announced dividend on
    # the calendar at its pay date until that cash date has arrived.
    awaiting_payment = (
        announced is not None
        and announced < as_of
        and isinstance(pay_date, datetime.date)
        and pay_date >= as_of
    )
    if announced is not None and announced < as_of and not awaiting_payment:
        announced = None
        pay_date = None

    # Each entry keeps the month the amount was estimated from, even if the
    # published ex-date moves it by a couple of weeks.
    entries = [{"ex": ex_date, "month_for_amount": ex_date.month, "status": "projected", "pay": None, "amount": None} for ex_date in dates]
    if announced is not None and announced >= as_of:
        nearest = None
        if entries:
            nearest = min(entries, key=lambda entry: abs((entry["ex"] - announced).days))
        if nearest is not None and abs((nearest["ex"] - announced).days) <= _ANNOUNCED_SNAP_DAYS:
            nearest["ex"] = announced
            nearest["status"] = "announced"
            nearest["pay"] = pay_date
        elif _month_key(announced) in set(window):
            entries.append({
                "ex": announced,
                "month_for_amount": announced.month,
                "status": "announced",
                "pay": pay_date,
                "amount": None,
            })
    elif awaiting_payment:
        # Do not snap this onto the next projected ex-date. A monthly payer's
        # next date is often within the snap window, and the unpaid dividend
        # is a separate cash event.
        pay_month_in = isinstance(pay_date, datetime.date) and _month_key(pay_date) in set(window)
        if pay_month_in or _month_key(announced) in set(window):
            entries.append({
                "ex": announced,
                "month_for_amount": announced.month,
                "status": "announced",
                "pay": pay_date,
                "amount": None,
            })
    for ex_date, amount in regular:
        if ex_date <= as_of or _month_key(ex_date) not in set(window):
            continue
        near = None
        for entry in entries:
            if abs((entry["ex"] - ex_date).days) <= 3:
                near = entry
                break
        if near is not None:
            near["ex"] = ex_date
            near["status"] = "announced"
            near["amount"] = amount
        else:
            entries.append({
                "ex": ex_date,
                "month_for_amount": ex_date.month,
                "status": "announced",
                "pay": None,
                "amount": amount,
            })

    lag = ex_to_pay_lag_days(announced, pay_date)

    by_month, flat_amount = _amounts_for_cycle(past, frequency, annual) if frequency else ({}, None)
    known_amounts = {ex_date: amount for ex_date, amount in regular}
    window_set = set(window)
    rows = []
    seen = set()
    for entry in sorted(entries, key=lambda item: item["ex"]):
        ex_date = entry["ex"]
        if ex_date in seen:
            continue
        paid = entry["pay"]
        if paid is None and entry["status"] == "announced" and ex_date == announced:
            paid = pay_date
        if paid is None and lag is not None and entry["status"] == "projected":
            paid = ex_date + datetime.timedelta(days=lag)
        unpaid = (
            entry["status"] == "announced"
            and ex_date < as_of
            and isinstance(paid, datetime.date)
            and paid >= as_of
        )
        if ex_date < as_of and not unpaid:
            continue
        seen.add(ex_date)
        amount = entry["amount"]
        if amount is None and ex_date in known_amounts:
            amount = known_amounts[ex_date]
        if amount is None:
            amount = by_month.get(entry["month_for_amount"], flat_amount)
        # The old cycle was dropped, but Yahoo still published this ex-date
        # and a forward rate. That rate is the cash for this one payment.
        if (amount is None or amount <= 0) and entry["status"] == "announced" and annual and annual > 0 and not frequency:
            amount = annual
        if amount is None or amount <= 0:
            continue
        cash_day = paid or ex_date
        month = _month_key(cash_day)
        if month not in window_set:
            month = _month_key(ex_date)
        if month not in window_set:
            continue
        rows.append({
            "exDate": ex_date.isoformat(),
            "payDate": paid.isoformat() if isinstance(paid, datetime.date) else None,
            "month": month,
            "amountPerShare": round(float(amount), 6),
            "status": entry["status"],
        })
    plan["payments"] = rows
    return plan


def dividend_income_plan(info, divs, as_of=None, months=12):
    """Forward dividend per share and the payments expected over the next year.

    The cadence is the same frequency logic the dividend history uses. A date
    Yahoo has published (exDividendDate, and dividendDate when it is present)
    is marked announced. Later dates are projected. An announced dividend
    whose ex-date has passed stays on the calendar at its pay date until
    that pay date arrives. Payments more than fifteen months old are
    ignored, so a lapsed dividend is not projected from ancient history.
    Missing history or a missing rate leaves those fields empty. This never raises.
    """
    info = info if isinstance(info, dict) else {}
    try:
        as_of = _as_of_date(as_of)
        month_count = int(months) if months else 12
    except (TypeError, ValueError):
        return empty_income_plan(info)
    if month_count < 1 or month_count > 24:
        month_count = 12
    try:
        return _build_income_plan(info, divs, as_of, month_count)
    except Exception:
        plan = empty_income_plan(info)
        try:
            plan["months"] = calendar_months(as_of, month_count)
        except Exception:
            pass
        return plan


@app.get("/api/fx")
async def fx_rates(currencies: str = "", fresh: bool = False, quote: str = "AUD"):
    """`quote` per one unit of each currency. One cached download for the set.

    `currencies` is comma-separated, for example USD,EUR,GBp. `quote` is the
    base currency (EUR, AUD, USD or GBP). A code with no pair is listed in
    `missing` and omitted from `rates`. The base currency itself is 1.
    """
    codes = [part.strip() for part in str(currencies or "").split(",") if part.strip()]
    base = normalize_base_currency(quote)
    try:
        return await asyncio.to_thread(rates_for, codes, base, fresh)
    except Exception:
        return {"quote": base, "rates": {}, "missing": codes}


app.mount("/", StaticFiles(directory="static", html=True), name="static")
