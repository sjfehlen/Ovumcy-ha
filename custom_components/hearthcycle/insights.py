"""Turn HearthCycle's day log into what the panel shows.

Pure functions with no Home Assistant imports, so they are easy to test.
Only the period fields of a day are kept: notes, mood, temperature, sex
activity and symptoms never leave the integration.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import mean, median
from typing import Any

from .const import FLOWS

MAX_CYCLES = 12


def _day(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def period_days(days: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The period-relevant days, keyed by ISO date.

    Each value is ``{"period": bool, "flow": str | None, "start": bool,
    "uncertain": bool}``. Days with neither a period nor a cycle start are left
    out.
    """
    result: dict[str, dict[str, Any]] = {}
    for entry in days:
        day = _day(entry.get("date"))
        if day is None:
            continue
        is_period = bool(entry.get("is_period"))
        start = bool(entry.get("cycle_start"))
        if not (is_period or start):
            continue
        flow = entry.get("flow")
        result[day.isoformat()] = {
            "period": is_period,
            "flow": flow if is_period and flow in FLOWS else None,
            "start": start,
            "uncertain": bool(entry.get("is_uncertain")),
        }
        if entry.get("changed_by"):
            result[day.isoformat()]["by"] = str(entry["changed_by"])
    return result


def apply_changes(
    held: dict[str, dict[str, Any]], feed: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Fold a /changes answer into the period days held.

    Idempotent by date: the feed's cursor overlaps, so a day can come twice.
    ``reset`` drops everything held and keeps the feed's days alone.
    """
    result = {} if feed.get("reset") else dict(held)
    for gone in feed.get("deleted") or []:
        day = _day(gone)
        if day is not None:
            result.pop(day.isoformat(), None)
    for entry in feed.get("days") or []:
        day = _day(entry.get("date"))
        if day is None:
            continue
        kept = period_days([entry])
        if kept:
            result.update(kept)
        else:
            # Changed so that it is no longer a period day or a cycle start.
            result.pop(day.isoformat(), None)
    return result


def server_cycles(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """HearthCycle's own cycle list (GET /cycles) in the panel's shape, newest first."""
    result = []
    for item in raw:
        start = _day(item.get("start"))
        if start is None:
            continue
        result.append(
            {
                "start": start.isoformat(),
                "length": item.get("cycle_length") or None,
                "period_length": item.get("period_length") or None,
                "current": not item.get("completed", False),
                "days_so_far": item.get("days_so_far"),
                "uncertain": bool(item.get("uncertain")),
                # The start comes from Settings → last period start (or
                # onboarding), not from a logged day.
                "stored_start": bool(item.get("from_stored_start")),
            }
        )
    result.sort(key=lambda c: c["start"], reverse=True)
    return result[:MAX_CYCLES]


def _cycle_starts(logged: dict[str, dict[str, Any]]) -> list[date]:
    """Cycle starts, oldest first.

    HearthCycle's own cycle_start marks are authoritative. Only when none exist at
    all is the first day of each run of period days used instead.
    """
    marked = sorted(date.fromisoformat(d) for d, v in logged.items() if v["start"])
    if marked:
        return marked
    period = sorted(date.fromisoformat(d) for d, v in logged.items() if v["period"])
    starts: list[date] = []
    for day in period:
        if not starts or (day - timedelta(days=1)).isoformat() not in logged:
            starts.append(day)
    return starts


def _period_length(logged: dict[str, dict[str, Any]], start: date) -> int:
    """Consecutive period days from a cycle start."""
    length = 0
    day = start
    while (entry := logged.get(day.isoformat())) and entry["period"]:
        length += 1
        day += timedelta(days=1)
    return length


def cycles(logged: dict[str, dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """The most recent cycles, newest first.

    The running cycle has ``length`` None and ``current`` True.
    """
    starts = [s for s in _cycle_starts(logged) if s <= today]
    result: list[dict[str, Any]] = []
    for index, start in enumerate(starts):
        nxt = starts[index + 1] if index + 1 < len(starts) else None
        result.append(
            {
                "start": start.isoformat(),
                "length": (nxt - start).days if nxt else None,
                "period_length": _period_length(logged, start) or None,
                "current": nxt is None,
            }
        )
    result.reverse()
    return result[:MAX_CYCLES]


def summary(cycle_list: list[dict[str, Any]]) -> dict[str, Any]:
    """Averages over the completed cycles shown."""
    lengths = [c["length"] for c in cycle_list if c["length"]]
    periods = [c["period_length"] for c in cycle_list if c["period_length"]]
    return {
        "completed": len(lengths),
        "average_length": round(mean(lengths), 1) if lengths else None,
        "median_length": median(lengths) if lengths else None,
        "shortest": min(lengths) if lengths else None,
        "longest": max(lengths) if lengths else None,
        "variation": (max(lengths) - min(lengths)) if len(lengths) > 1 else None,
        "average_period": round(mean(periods), 1) if periods else None,
    }


def predicted_period(overview: dict[str, Any]) -> list[str]:
    """The days of the next predicted period, empty when HearthCycle withholds it."""
    start = _day(overview.get("next_period_start"))
    if start is None:
        return []
    length = overview.get("average_period_length")
    try:
        length = round(float(length))
    except (TypeError, ValueError):
        length = 5
    length = min(max(length, 1), 10)
    return [(start + timedelta(days=i)).isoformat() for i in range(length)]
