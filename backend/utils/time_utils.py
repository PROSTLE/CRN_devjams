"""
utils/time_utils.py — one place that knows timestamps come back differently
from the dev and production databases.

THE PROBLEM
-----------
Every timestamp column in models/db_models.py is declared
`DateTime(timezone=True)`, which reads as a promise that what comes back is
timezone-aware. On PostgreSQL it is. On SQLite it is not: SQLite has no
native date type, SQLAlchemy stores an ISO string, and the value returned
is a NAIVE `datetime`.

So `datetime.now(timezone.utc) - session.started_at` — which is exactly how
session duration and inter-session gaps are computed — raises

    TypeError: can't subtract offset-naive and offset-aware datetimes

on the dev database and works fine on the production one. `POST
/session/end` hit this on every call, meaning no session could be closed,
no averages written, no trajectory row logged and no pattern summary
recomputed. Nothing in the old suite called that endpoint, so it went
unnoticed.

Normalising at the boundary is the fix rather than making the arithmetic
defensive at each of the several call sites, which is how one of them ends
up forgotten.

Naive values are interpreted as UTC because that is what wrote them:
`server_default=func.now()` under SQLite records UTC, and the application
only ever constructs timestamps with `datetime.now(timezone.utc)`.
"""

from datetime import datetime, timezone
from typing import Optional


def as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Return `value` as a timezone-aware UTC datetime, or None."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hours_between(earlier: Optional[datetime], later: Optional[datetime]) -> Optional[float]:
    """Positive hours from `earlier` to `later`, or None if not computable.

    Returns None for a non-positive gap rather than a negative number: a
    zero or backwards interval means the clock moved or the rows were
    written out of order, and neither is a duration a model should be
    handed as though it were measured.
    """
    a, b = as_utc(earlier), as_utc(later)
    if a is None or b is None:
        return None
    gap = (b - a).total_seconds() / 3600.0
    return gap if gap > 0 else None
