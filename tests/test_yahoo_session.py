"""Yahoo session reset after consecutive failures, with a cooldown.

Run: python tests/test_yahoo_session.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yahoo_cache


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def _fresh(clock):
    yahoo_cache._consecutive_failures = 0
    yahoo_cache._last_reset_at = 0.0
    yahoo_cache._reset_clock = clock
    resets = []
    yahoo_cache.reset_yahoo_session = lambda: resets.append(clock.t)
    return resets


def test_three_failures_in_a_row_reset_the_session():
    clock = Clock()
    resets = _fresh(clock)
    assert yahoo_cache.note_yahoo_failure() is False
    assert yahoo_cache.note_yahoo_failure() is False
    assert resets == []
    assert yahoo_cache.note_yahoo_failure() is True
    assert resets == [100.0]
    assert yahoo_cache._consecutive_failures == 0


def test_success_clears_the_failure_count():
    clock = Clock()
    resets = _fresh(clock)
    yahoo_cache.note_yahoo_failure()
    yahoo_cache.note_yahoo_failure()
    yahoo_cache.note_yahoo_success()
    assert yahoo_cache._consecutive_failures == 0
    yahoo_cache.note_yahoo_failure()
    yahoo_cache.note_yahoo_failure()
    assert resets == []
    assert yahoo_cache.note_yahoo_failure() is True
    assert len(resets) == 1


def test_cooldown_blocks_a_second_reset():
    clock = Clock()
    resets = _fresh(clock)
    for _ in range(3):
        yahoo_cache.note_yahoo_failure()
    assert len(resets) == 1
    for _ in range(3):
        yahoo_cache.note_yahoo_failure()
    assert len(resets) == 1
    clock.t = 100.0 + yahoo_cache.YAHOO_RESET_COOLDOWN_SECONDS
    assert yahoo_cache.note_yahoo_failure() is True
    assert len(resets) == 2


def test_one_missing_ticker_does_not_reset():
    clock = Clock()
    resets = _fresh(clock)
    yahoo_cache.clear_market_cache()

    def missing():
        raise yahoo_cache._SkipCache({})

    try:
        yahoo_cache.cached_load(("info", "NOPE"), 60, missing)
    except yahoo_cache._SkipCache:
        pass
    assert resets == []
    assert yahoo_cache._consecutive_failures == 0
    yahoo_cache.clear_market_cache()


if __name__ == "__main__":
    original_reset = yahoo_cache.reset_yahoo_session
    original_clock = yahoo_cache._reset_clock
    try:
        test_three_failures_in_a_row_reset_the_session()
        test_success_clears_the_failure_count()
        test_cooldown_blocks_a_second_reset()
        test_one_missing_ticker_does_not_reset()
    finally:
        yahoo_cache.reset_yahoo_session = original_reset
        yahoo_cache._reset_clock = original_clock
        yahoo_cache._consecutive_failures = 0
        yahoo_cache._last_reset_at = 0.0
    print("All Yahoo session tests passed.")
