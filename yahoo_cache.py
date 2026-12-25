"""In-memory cache for Yahoo Finance responses.

Quote fields (price, yield, ratios) are reused for a short interval.
Dividend history and financial statements change slowly, so they stay
cached much longer. The cache is process-local, bounded, and safe to
call from the worker threads that run blocking yfinance calls.
"""
import random
import threading
import time
from collections import OrderedDict

import yfinance as yf
from yfinance.exceptions import YFRateLimitError


# Quote data moves during the session. Statements and dividend history do not.
INFO_TTL_SECONDS = 20 * 60
DIVIDEND_TTL_SECONDS = 18 * 60 * 60
STATEMENT_TTL_SECONDS = 18 * 60 * 60
HISTORY_TTL_SECONDS = 20 * 60
CALENDAR_TTL_SECONDS = 12 * 60 * 60
# Monthly prices and annual EPS feed the 5-year averages. They change slowly,
# so a watchlist refresh should reuse them for a day.
AVERAGE_TTL_SECONDS = 24 * 60 * 60
# FX is a live quote, and a portfolio refresh should not keep a stale rate
# for the whole quote TTL. Ten minutes is short enough to follow the session.
FX_TTL_SECONDS = 10 * 60

# A full watchlist plus a few open analyses. Oldest entries are dropped first.
CACHE_MAX_ENTRIES = 512

# yfinance calls block, so this caps how many run at once.
YAHOO_CONCURRENCY = 8
YAHOO_ATTEMPTS = 3
# A stuck crumb fails every ticker at once. Three finished calls in a row
# is past one bad symbol. The cooldown stops concurrent failures from
# resetting the session in a loop.
YAHOO_RESET_AFTER = 3
YAHOO_RESET_COOLDOWN_SECONDS = 60


class _Miss:
    """Sentinel for a cache miss. Stored values may themselves be None."""


CACHE_MISS = _Miss()


class _SkipCache(Exception):
    """A successful fetch that should be returned but not stored."""

    def __init__(self, value):
        self.value = value


class TTLCache:
    """Thread-safe LRU cache. Each entry expires after its own TTL.

    `clock` is injectable so tests can expire entries without sleeping.
    A time of exactly `stored_at + ttl` is already expired.
    """

    def __init__(self, max_entries, clock=None):
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self.max_entries = int(max_entries)
        self._clock = clock or time.monotonic
        self._items = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        now = self._clock()
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return CACHE_MISS
            expires_at, value = item
            if expires_at <= now:
                del self._items[key]
                return CACHE_MISS
            self._items.move_to_end(key)
            return value

    def set(self, key, value, ttl):
        now = self._clock()
        with self._lock:
            if key in self._items:
                del self._items[key]
            self._items[key] = (now + ttl, value)
            self._evict_locked(now)

    def delete(self, key):
        with self._lock:
            self._items.pop(key, None)

    def clear(self):
        with self._lock:
            self._items.clear()

    def __len__(self):
        with self._lock:
            return len(self._items)

    def _evict_locked(self, now):
        expired = [key for key, (expires_at, _) in self._items.items() if expires_at <= now]
        for key in expired:
            del self._items[key]
        while len(self._items) > self.max_entries:
            self._items.popitem(last=False)


MARKET_CACHE = TTLCache(CACHE_MAX_ENTRIES)

_YAHOO = threading.BoundedSemaphore(YAHOO_CONCURRENCY)
_flight_lock = threading.Lock()
_flights = {}

_session_lock = threading.Lock()
_consecutive_failures = 0
_last_reset_at = 0.0
_reset_clock = time.monotonic


class _Flight:
    def __init__(self):
        self.event = threading.Event()
        self.value = CACHE_MISS
        self.error = None


def clear_market_cache():
    """Drop cached Yahoo data and any in-flight markers. Used by tests."""
    MARKET_CACHE.clear()
    with _flight_lock:
        _flights.clear()


def reset_yahoo_session():
    """Drop the shared yfinance cookie and crumb so the next call starts fresh.

    yfinance 1.9 keeps one YfData singleton. A stale crumb stays until the
    process restarts unless the cookie, the crumb, and the saved cookie are
    cleared and the HTTP session is replaced.
    """
    try:
        from yfinance.data import YfData
        from yfinance._http import new_session
    except Exception:
        return
    data = YfData()
    with data._cookie_lock:
        data._crumb = None
        data._cookie = None
        session = getattr(data, "_session", None)
        if session is not None:
            try:
                session.cookies.clear()
            except Exception:
                pass
    try:
        data._set_session(new_session())
    except Exception:
        pass
    try:
        from yfinance.cache import get_cookie_cache
        cache = get_cookie_cache()
        for strategy in ("basic", "csrf", "curlCffi"):
            cache.store(strategy, None)
    except Exception:
        pass


def note_yahoo_success():
    """A finished Yahoo call worked. The consecutive-failure count starts over."""
    global _consecutive_failures
    with _session_lock:
        _consecutive_failures = 0


def note_yahoo_failure():
    """Count one failed Yahoo call. Reset the session after enough in a row.

    Returns True when this call reset the session. A reset inside the
    cooldown is skipped, and the counter stays so a later call can reset
    once the cooldown has passed.
    """
    global _consecutive_failures, _last_reset_at
    with _session_lock:
        _consecutive_failures += 1
        if _consecutive_failures < YAHOO_RESET_AFTER:
            return False
        now = _reset_clock()
        if _last_reset_at and now - _last_reset_at < YAHOO_RESET_COOLDOWN_SECONDS:
            return False
        reset_yahoo_session()
        _last_reset_at = now
        _consecutive_failures = 0
        return True


def _note_yahoo_result(failed):
    if failed:
        note_yahoo_failure()
    else:
        note_yahoo_success()


def _symbol_key(symbol) -> str:
    return str(symbol or "").strip().upper()


def _is_transient(exc) -> bool:
    if isinstance(exc, YFRateLimitError):
        return True
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    name = type(exc).__name__.lower()
    if "timeout" in name or "connection" in name or name in {
        "chunkedencodingerror",
        "remotedisconnected",
        "protocolerror",
    }:
        return True
    status = getattr(exc, "status_code", None)
    response = getattr(exc, "response", None)
    if status is None and response is not None:
        status = getattr(response, "status_code", None)
    if status in {429, 500, 502, 503, 504}:
        return True
    text = str(exc).lower()
    return "too many requests" in text or "rate limit" in text


def _backoff(attempt):
    # 0.5s, 1s, 2s, plus a little jitter so parallel retries do not line up.
    delay = min(4.0, 0.5 * (2 ** attempt))
    time.sleep(delay + random.uniform(0, 0.25))


def _retry(loader):
    last_error = None
    for attempt in range(YAHOO_ATTEMPTS):
        try:
            return loader()
        except _SkipCache:
            raise
        except Exception as exc:
            last_error = exc
            if attempt == YAHOO_ATTEMPTS - 1 or not _is_transient(exc):
                raise
            _backoff(attempt)
    raise last_error


def cached_load(key, ttl, loader, fresh=False):
    """Return the cached value for `key`, or compute it once and store it.

    Concurrent callers for the same key share one fetch. `fresh=True` ignores
    a stored value and replaces it. Failures are not cached.
    """
    if not fresh:
        hit = MARKET_CACHE.get(key)
        if hit is not CACHE_MISS:
            return hit

    with _flight_lock:
        flight = _flights.get(key)
        if flight is None:
            flight = _Flight()
            _flights[key] = flight
            leader = True
        else:
            leader = False

    if not leader:
        if not flight.event.wait(120):
            raise TimeoutError("timed out waiting for Yahoo data")
        if flight.error is not None:
            raise flight.error
        return flight.value

    try:
        if not fresh:
            hit = MARKET_CACHE.get(key)
            if hit is not CACHE_MISS:
                flight.value = hit
                return hit
        with _YAHOO:
            if not fresh:
                hit = MARKET_CACHE.get(key)
                if hit is not CACHE_MISS:
                    flight.value = hit
                    return hit
            try:
                value = _retry(loader)
            except _SkipCache:
                raise
            except Exception:
                _note_yahoo_result(True)
                raise
            _note_yahoo_result(False)
        MARKET_CACHE.set(key, value, ttl)
        flight.value = value
        return value
    except Exception as exc:
        flight.error = exc
        raise
    finally:
        with _flight_lock:
            if _flights.get(key) is flight:
                _flights.pop(key, None)
        flight.event.set()


def call_yahoo(loader):
    """Run one blocking Yahoo call under the shared concurrency cap, with retries."""
    with _YAHOO:
        try:
            value = _retry(loader)
        except Exception:
            _note_yahoo_result(True)
            raise
        _note_yahoo_result(False)
        return value


def cached_info(symbol, fresh=False) -> dict:
    key = ("info", _symbol_key(symbol))

    def load():
        info = yf.Ticker(symbol).info
        if not isinstance(info, dict):
            info = {}
        # An empty payload is usually a missing ticker, sometimes a rate-limit
        # stub. Either way it must not stick in the cache for the whole TTL.
        if not info.get("quoteType"):
            raise _SkipCache(info)
        return info

    try:
        return cached_load(key, INFO_TTL_SECONDS, load, fresh=fresh)
    except _SkipCache as exc:
        return exc.value


def cached_dividends(symbol, fresh=False):
    key = ("div", _symbol_key(symbol))

    def load():
        return yf.Ticker(symbol).dividends

    return cached_load(key, DIVIDEND_TTL_SECONDS, load, fresh=fresh)


def cached_statements(symbol, fresh=False):
    """Balance sheet and income statement, used only for the Debt/EBITDA fallback."""
    key = ("stmt", _symbol_key(symbol))

    def load():
        stock = yf.Ticker(symbol)
        return stock.balance_sheet, stock.financials

    return cached_load(key, STATEMENT_TTL_SECONDS, load, fresh=fresh)


def cached_cashflow(symbol, fresh=False):
    """Annual cash-flow statement. Same long TTL as the other statements.

    The watchlist uses this for the free-cash-flow payout. A warm refresh
    must not download it again.
    """
    key = ("cf", _symbol_key(symbol))

    def load():
        return yf.Ticker(symbol).cashflow

    return cached_load(key, STATEMENT_TTL_SECONDS, load, fresh=fresh)


def cached_monthly_prices(symbol, fresh=False):
    """Up to 10 years of monthly closes, for the dividend-yield average.

    The list is plain dicts so it can be cached and handed to the scorer
    without keeping a DataFrame. An empty frame is cached too: a ticker
    with no monthly history should not be downloaded again on every refresh.
    A raised error is not cached.
    """
    key = ("monthly", _symbol_key(symbol))

    def load():
        hist = yf.Ticker(symbol).history(period="10y", interval="1mo", auto_adjust=True)
        rows = []
        if hist is not None and not getattr(hist, "empty", True) and "Close" in getattr(hist, "columns", []):
            for ts, row in hist.iterrows():
                try:
                    close = float(row["Close"])
                except (TypeError, ValueError, KeyError):
                    continue
                if close != close or close <= 0:
                    continue
                try:
                    day = ts.strftime("%Y-%m-%d")
                except AttributeError:
                    day = str(ts)[:10]
                rows.append({"date": day, "close": close})
        return rows

    return cached_load(key, AVERAGE_TTL_SECONDS, load, fresh=fresh)


def cached_financials(symbol, fresh=False):
    """Annual income statement. Used for trailing EPS, same long TTL as the averages."""
    key = ("fin", _symbol_key(symbol))

    def load():
        return yf.Ticker(symbol).financials

    return cached_load(key, AVERAGE_TTL_SECONDS, load, fresh=fresh)


def cached_balance_sheet(symbol, fresh=False):
    """Annual balance sheet. Share count lives here when the income statement has no EPS line."""
    key = ("bs", _symbol_key(symbol))

    def load():
        return yf.Ticker(symbol).balance_sheet

    return cached_load(key, AVERAGE_TTL_SECONDS, load, fresh=fresh)


def cached_price_history(symbol, fresh=False):
    """One year of weekly closes, in the shape the price chart already expects."""
    key = ("hist", _symbol_key(symbol))

    def load():
        hist = yf.Ticker(symbol).history(period="1y", interval="1wk")
        rows = []
        if hist is not None and not getattr(hist, "empty", True):
            for ts, row in hist.iterrows():
                rows.append({
                    "date": ts.strftime("%Y-%m-%d"),
                    "close": round(float(row["Close"]), 2),
                })
        return rows

    return cached_load(key, HISTORY_TTL_SECONDS, load, fresh=fresh)


def _last_positive(series):
    """Last finite number above zero, skipping trailing blanks."""
    try:
        values = series.dropna()
        if len(values) == 0:
            return None
        value = float(values.iloc[-1])
    except (TypeError, ValueError, IndexError, AttributeError):
        return None
    if value != value or value <= 0:
        return None
    return value


def _close_rows(frame):
    """Map a yfinance download frame to {symbol: last close}.

    A one-symbol download and a multi-symbol download both come back with a
    two-level column index in current yfinance. Older frames with a plain
    Close column are accepted too. A missing close is left out, not stored
    as zero.
    """
    found = {}
    if frame is None or getattr(frame, "empty", True):
        return found
    columns = getattr(frame, "columns", None)
    if columns is None:
        return found
    try:
        levels = columns.nlevels
    except AttributeError:
        levels = 1
    if levels >= 2:
        try:
            level0 = set(columns.get_level_values(0))
            level1 = set(columns.get_level_values(1))
        except (AttributeError, IndexError, TypeError):
            return found
        if "Close" in level0:
            field_level, ticker_level = 0, 1
        elif "Close" in level1:
            field_level, ticker_level = 1, 0
        else:
            return found
        for key in columns:
            try:
                if key[field_level] != "Close":
                    continue
                symbol = str(key[ticker_level])
            except (IndexError, TypeError):
                continue
            value = _last_positive(frame[key])
            if value is not None:
                found[symbol] = value
        return found
    if "Close" in columns:
        value = _last_positive(frame["Close"])
        if value is not None:
            found["Close"] = value
    return found


def cached_fx_pairs(bases, fresh=False):
    """AUD per one unit of each major currency.

    `bases` are ISO codes such as USD or GBP. AUD is not a pair. Every code
    that is not already cached is downloaded in one request. A pair that
    comes back empty is omitted and not cached, so the next refresh can try
    again. Failures are not cached.
    """
    ordered = []
    seen = set()
    for raw in bases or []:
        base = str(raw or "").strip().upper()
        if not base or base == "AUD" or base in seen:
            continue
        seen.add(base)
        ordered.append(base)

    found = {}
    missing = []
    for base in ordered:
        key = ("fx", base + "AUD")
        if not fresh:
            hit = MARKET_CACHE.get(key)
            if hit is not CACHE_MISS:
                found[base] = hit
                continue
        missing.append(base)
    if not missing:
        return found

    symbols = [base + "AUD=X" for base in missing]

    def load():
        frame = yf.download(
            symbols,
            period="5d",
            interval="1d",
            progress=False,
            threads=False,
            group_by="column",
        )
        # An empty frame is a failed session, not a rate. Raising lets the
        # shared failure count see it. The caller still gets no rate.
        if frame is None or getattr(frame, "empty", True):
            raise RuntimeError("empty fx download")
        return frame

    try:
        parsed = _close_rows(call_yahoo(load))
    except Exception:
        parsed = {}

    for base, symbol in zip(missing, symbols):
        value = parsed.get(symbol)
        if value is None:
            continue
        MARKET_CACHE.set(("fx", base + "AUD"), value, FX_TTL_SECONDS)
        found[base] = value
    return found


def cached_dividend_date(symbol, fresh=False):
    key = ("cal", _symbol_key(symbol))

    def load():
        calendar = yf.Ticker(symbol).calendar
        if isinstance(calendar, dict):
            value = calendar.get("Dividend Date")
            return None if value is None else str(value)
        if hasattr(calendar, "index") and "Dividend Date" in calendar.index:
            return str(calendar.loc["Dividend Date"].iloc[0])
        return None

    return cached_load(key, CALENDAR_TTL_SECONDS, load, fresh=fresh)
