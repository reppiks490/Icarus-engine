"""One timestamp contract for the federation monitors.

Both monitors read timestamps written by other systems. A timestamp without an
offset is not evidence of freshness: its UTC meaning is ambiguous, and guessing
UTC can turn an old or malformed value into a fresh-looking one. This module
rejects such values instead of guessing, and both ``cl_lab.watch`` and
``tools.data_sentinel`` route through it so a naive value is treated exactly
the same everywhere.
"""
from __future__ import annotations

from datetime import datetime, timezone


def parse_aware_utc(value):
    """Return ``value`` as a UTC datetime, or None when it is not unambiguous.

    Accepted: ISO-8601 strings with ``Z`` or an explicit offset. Rejected:
    non-strings, blanks, unparseable text, and naive datetimes.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)
