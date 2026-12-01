"""Unit tests for the Home Assistant-independent logic (core.py)."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
import importlib.util
from pathlib import Path
import sys

import pytest

_CORE = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "guest_access_manager"
    / "core.py"
)
_spec = importlib.util.spec_from_file_location("gam_core", _CORE)
core = importlib.util.module_from_spec(_spec)
sys.modules["gam_core"] = core
_spec.loader.exec_module(core)

TZ = timezone(timedelta(hours=1))


def dt(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


# --- secrets ----------------------------------------------------------------


def test_token_is_long_and_unique():
    tokens = {core.generate_token() for _ in range(100)}
    assert len(tokens) == 100
    assert all(len(t) >= 43 for t in tokens)


def test_pin_format():
    for _ in range(200):
        pin = core.generate_pin()
        assert len(pin) == 6 and pin.isdigit()


def test_pin_hash_roundtrip():
    salt = core.generate_salt()
    hashed = core.hash_pin("012345", salt)
    assert core.secure_equals(hashed, core.hash_pin("012345", salt))
    assert not core.secure_equals(hashed, core.hash_pin("012346", salt))
    assert not core.secure_equals(hashed, core.hash_pin("012345", core.generate_salt()))


def test_secure_equals_handles_missing():
    assert not core.secure_equals(None, "a")
    assert not core.secure_equals("", "")


# --- hours ------------------------------------------------------------------


def test_parse_hours_empty_means_whole_day():
    assert core.parse_hours("") == []
    assert core.parse_hours(None) == []
    assert core.in_hours(time(3, 0), [])


def test_parse_hours_multiple():
    ranges = core.parse_hours("08:00-10:00, 17:00 - 19:30")
    assert ranges == [(time(8), time(10)), (time(17), time(19, 30))]


@pytest.mark.parametrize(
    "bad", ["8-10", "25:00-26:00", "08:00-08:00", "08:00-10:00,", "abc"]
)
def test_parse_hours_invalid(bad):
    with pytest.raises(ValueError):
        core.parse_hours(bad)


def test_in_hours_boundaries():
    ranges = core.parse_hours("08:00-10:00")
    assert core.in_hours(time(8, 0), ranges)
    assert core.in_hours(time(9, 59), ranges)
    assert not core.in_hours(time(10, 0), ranges)
    assert not core.in_hours(time(7, 59), ranges)


def test_in_hours_across_midnight():
    ranges = core.parse_hours("22:00-02:00")
    assert core.in_hours(time(23, 0), ranges)
    assert core.in_hours(time(1, 0), ranges)
    assert not core.in_hours(time(12, 0), ranges)


def test_hours_pattern_matches_parser():
    import re

    pattern = re.compile(core.HOURS_PATTERN)
    for ok in ["", "08:00-10:00", "8:00-10:00, 17:00-19:00"]:
        assert pattern.match(ok)
    for bad in ["8-10", "08:00-10:00,"]:
        assert not pattern.match(bad)


# --- status -----------------------------------------------------------------


def test_status_flow():
    ranges = core.parse_hours("08:00-10:00, 17:00-19:00")
    start, end = dt(4, 0), dt(6, 20)
    status = lambda now: core.evaluate_status(now, True, start, end, ranges)  # noqa: E731
    assert status(dt(3, 9)) == core.STATUS_SCHEDULED
    assert status(dt(4, 9)) == core.STATUS_ACTIVE
    assert status(dt(4, 12)) == core.STATUS_OUTSIDE_HOURS
    assert status(dt(6, 18)) == core.STATUS_ACTIVE
    assert status(dt(6, 20)) == core.STATUS_EXPIRED


def test_status_without_invitation():
    assert (
        core.evaluate_status(dt(4, 9), False, dt(4, 0), dt(5, 0), [])
        == core.STATUS_NONE
    )
    assert core.evaluate_status(dt(4, 9), True, None, dt(5, 0), []) == core.STATUS_NONE


# --- limiter ----------------------------------------------------------------


def test_limiter_progressive_and_never_permanent():
    limiter = core.AttemptLimiter()
    now = 1000.0
    for _ in range(2):
        limiter.register_failure("ip", now)
    assert limiter.retry_after("ip", now) == 0
    limiter.register_failure("ip", now)  # 3rd failure
    assert limiter.retry_after("ip", now) == 60
    assert limiter.retry_after("ip", now + 61) == 0
    for _ in range(5):  # 8 failures
        limiter.register_failure("ip", now + 100)
    assert limiter.retry_after("ip", now + 100) == 900
    # forgotten an hour after the last failure
    assert limiter.retry_after("ip", now + 100 + 3601) == 0


def test_limiter_keys_are_independent_and_reset():
    limiter = core.AttemptLimiter()
    for _ in range(3):
        limiter.register_failure("a", 0)
    assert limiter.retry_after("b", 0) == 0
    limiter.reset("a")
    assert limiter.retry_after("a", 0) == 0


def test_limiter_bounded_memory():
    limiter = core.AttemptLimiter(max_keys=10)
    for i in range(50):
        limiter.register_failure(f"ip{i}", float(i))
    assert len(limiter._entries) == 10
