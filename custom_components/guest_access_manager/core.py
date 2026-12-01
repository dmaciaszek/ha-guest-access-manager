"""Pure logic of Guest Access Manager.

This module has no Home Assistant imports, so it can be unit-tested on its own.
It contains: secret generation and hashing, access-hours parsing, access-window
evaluation and the progressive attempt limiter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time
import hashlib
import hmac
import re
import secrets

PBKDF2_ITERATIONS = 200_000
TOKEN_BYTES = 32  # 256 bits
PIN_DIGITS = 6

STATUS_NONE = "none"
STATUS_SCHEDULED = "scheduled"
STATUS_ACTIVE = "active"
STATUS_OUTSIDE_HOURS = "outside_hours"
STATUS_EXPIRED = "expired"
STATUSES = [
    STATUS_NONE,
    STATUS_SCHEDULED,
    STATUS_ACTIVE,
    STATUS_OUTSIDE_HOURS,
    STATUS_EXPIRED,
]

# --------------------------------------------------------------------------- #
# Secrets
# --------------------------------------------------------------------------- #


def generate_token() -> str:
    """Return a URL-safe random token (256 bits of entropy)."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def generate_pin(digits: int = PIN_DIGITS) -> str:
    """Return a random numeric PIN with leading zeros preserved."""
    return f"{secrets.randbelow(10**digits):0{digits}d}"


def generate_salt() -> str:
    """Return a random hex salt."""
    return secrets.token_hex(16)


def hash_token(token: str) -> str:
    """Hash a high-entropy token. A plain SHA-256 is enough for 256-bit input."""
    return hashlib.sha256(token.encode()).hexdigest()


def hash_pin(pin: str, salt: str) -> str:
    """Hash a low-entropy PIN with a salt and a slow KDF (CPU-bound, run in executor)."""
    return hashlib.pbkdf2_hmac(
        "sha256", pin.encode(), bytes.fromhex(salt), PBKDF2_ITERATIONS
    ).hex()


def secure_equals(left: str | None, right: str | None) -> bool:
    """Constant-time comparison that tolerates missing values."""
    if not left or not right:
        return False
    return hmac.compare_digest(left.encode(), right.encode())


# --------------------------------------------------------------------------- #
# Access hours
# --------------------------------------------------------------------------- #

_RANGE_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")
HOURS_PATTERN = (
    r"^\s*$|^\s*\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}"
    r"(\s*,\s*\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2})*\s*$"
)


def parse_hours(text: str | None) -> list[tuple[time, time]]:
    """Parse '08:00-10:00, 17:00-19:00' into time ranges.

    An empty text means the whole day. A range whose start is later than its end
    crosses midnight (e.g. '22:00-02:00'). Raises ValueError on bad input.
    """
    if text is None or not text.strip():
        return []
    ranges: list[tuple[time, time]] = []
    for part in text.split(","):
        match = _RANGE_RE.match(part)
        if not match:
            raise ValueError(f"Invalid range: {part.strip()!r}")
        h1, m1, h2, m2 = (int(g) for g in match.groups())
        start, end = time(h1, m1), time(h2, m2)  # raises ValueError if out of range
        if start == end:
            raise ValueError(f"Empty range: {part.strip()!r}")
        ranges.append((start, end))
    return ranges


def in_hours(now: time, ranges: list[tuple[time, time]]) -> bool:
    """Return True if the local time falls inside any range (or ranges is empty)."""
    if not ranges:
        return True
    for start, end in ranges:
        if start < end:
            if start <= now < end:
                return True
        elif now >= start or now < end:  # crosses midnight
            return True
    return False


def evaluate_status(
    now: datetime,
    has_invitation: bool,
    valid_from: datetime | None,
    valid_until: datetime | None,
    ranges: list[tuple[time, time]],
) -> str:
    """Return the access status for a moment in time.

    All datetimes are tz-aware; `now` must be in the local time zone, because the
    access hours are local wall-clock times.
    """
    if not has_invitation or valid_from is None or valid_until is None:
        return STATUS_NONE
    if now >= valid_until:
        return STATUS_EXPIRED
    if now < valid_from:
        return STATUS_SCHEDULED
    if not in_hours(now.time(), ranges):
        return STATUS_OUTSIDE_HOURS
    return STATUS_ACTIVE


# --------------------------------------------------------------------------- #
# Attempt limiter
# --------------------------------------------------------------------------- #

# (minimum number of failures, delay in seconds before the next attempt)
DEFAULT_STEPS: tuple[tuple[int, int], ...] = ((3, 60), (5, 300), (8, 900))
FORGET_AFTER = 3600  # failures older than this (since the last failure) are forgotten


@dataclass
class _Entry:
    failures: int = 0
    last_failure: float = 0.0


@dataclass
class AttemptLimiter:
    """Progressive delay per key (e.g. client IP). Never blocks permanently."""

    steps: tuple[tuple[int, int], ...] = DEFAULT_STEPS
    forget_after: float = FORGET_AFTER
    max_keys: int = 1000
    _entries: dict[str, _Entry] = field(default_factory=dict)

    def _entry(self, key: str, now: float) -> _Entry | None:
        entry = self._entries.get(key)
        if entry and now - entry.last_failure > self.forget_after:
            del self._entries[key]
            return None
        return entry

    def retry_after(self, key: str, now: float) -> int:
        """Seconds the key must wait before the next attempt (0 = allowed)."""
        entry = self._entry(key, now)
        if entry is None:
            return 0
        delay = 0
        for min_failures, seconds in self.steps:
            if entry.failures >= min_failures:
                delay = seconds
        remaining = entry.last_failure + delay - now
        return max(0, int(remaining + 0.999))

    def register_failure(self, key: str, now: float) -> int:
        """Record a failure and return the number of failures for the key."""
        entry = self._entry(key, now)
        if entry is None:
            if len(self._entries) >= self.max_keys:
                oldest = min(self._entries, key=lambda k: self._entries[k].last_failure)
                del self._entries[oldest]
            entry = self._entries[key] = _Entry()
        entry.failures += 1
        entry.last_failure = now
        return entry.failures

    def reset(self, key: str | None = None) -> None:
        """Forget one key or everything."""
        if key is None:
            self._entries.clear()
        else:
            self._entries.pop(key, None)
