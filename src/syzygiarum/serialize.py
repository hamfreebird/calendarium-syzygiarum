"""Structured JSON-compatible records and CSV rows for published tables."""

from __future__ import annotations

from typing import Any

from .errors import UnsupportedTimeScaleError
from .model import CalendarMoment, Instant, LunarDay, Month, MonthEvent
from .timeutil import (
    TimeScale,
    format_dual_time,
    format_instant,
    publication_resolution_seconds,
    utc_is_available,
)


def time_to_dict(
    instant: Instant,
    *,
    timezone: str | None = None,
    ts=None,
) -> dict[str, Any]:
    """A machine-readable timestamp record in all supported scales."""

    record: dict[str, Any] = {
        "tt": format_instant(instant, scale=TimeScale.TT, ts=ts),
        "tai": format_instant(instant, scale=TimeScale.TAI, ts=ts),
        "utc": None,
        "publication_resolution_seconds": publication_resolution_seconds(instant),
        "tt_jd": instant.tt_jd,
        "tt_seconds_since_j2000": instant.tt_seconds,
    }
    if utc_is_available(instant):
        record["utc"] = format_instant(instant, scale=TimeScale.UTC, ts=ts)
    if timezone is not None:
        if not utc_is_available(instant):
            raise UnsupportedTimeScaleError(
                "timezone-labelled output requires UTC, which is unavailable before 1972; "
                "omit timezone for earlier dates"
            )
        record["local"] = format_instant(instant, timezone=timezone, ts=ts)
    return record


def event_to_dict(
    event: MonthEvent,
    *,
    timezone: str | None = None,
    ts=None,
) -> dict[str, Any]:
    return {
        "phase": event.phase.machine_name,
        "name_zh": event.phase.name_zh,
        "angle_degrees": event.phase.angle_degrees,
        "month_number": event.month_number,
        "day": event.day,
        "age_days": event.age_days,
        "instant": time_to_dict(event.instant, timezone=timezone, ts=ts),
    }


def day_to_dict(
    day: LunarDay,
    *,
    timezone: str | None = None,
    ts=None,
) -> dict[str, Any]:
    return {
        "label": day.label,
        "month_number": day.month_number,
        "day": day.day,
        "age_start_days": day.age_start_days,
        "age_end_days": day.age_end_days,
        "duration_seconds": day.duration_seconds,
        "duration_days": day.duration_days,
        "start": time_to_dict(day.start, timezone=timezone, ts=ts),
        "end": time_to_dict(day.end, timezone=timezone, ts=ts),
        "events": [event_to_dict(event, timezone=timezone, ts=ts) for event in day.events],
    }


def month_to_dict(
    month: Month,
    *,
    timezone: str | None = None,
    ts=None,
) -> dict[str, Any]:
    return {
        "label": month.label,
        "number": month.number,
        "start": time_to_dict(month.start, timezone=timezone, ts=ts),
        "end": time_to_dict(month.end, timezone=timezone, ts=ts),
        "length_seconds": month.length_seconds,
        "length_days": month.length_days,
        "day_count": month.day_count,
        "events": [event_to_dict(event, timezone=timezone, ts=ts) for event in month.events],
        "days": [day_to_dict(day, timezone=timezone, ts=ts) for day in month.days()],
    }


def moment_to_dict(
    moment: CalendarMoment,
    *,
    timezone: str | None = None,
    ts=None,
) -> dict[str, Any]:
    return {
        "label": moment.label,
        "month_number": moment.month_number,
        "day": moment.day,
        "age_days": moment.age_days,
        "instant": time_to_dict(moment.instant, timezone=timezone, ts=ts),
        "date_interval": day_to_dict(moment.lunar_day, timezone=timezone, ts=ts),
    }


def event_to_csv_row(
    event: MonthEvent,
    *,
    timezone: str | None = None,
    ts=None,
) -> dict[str, str | int | float]:
    instant = event.instant
    return {
        "month_number": event.month_number,
        "day": event.day,
        "phase": event.phase.machine_name,
        "name_zh": event.phase.name_zh,
        "angle_degrees": event.phase.angle_degrees,
        "age_days": repr(event.age_days),
        "times": format_dual_time(instant, timezone=timezone, ts=ts),
    }


def day_to_csv_row(
    day: LunarDay,
    *,
    timezone: str | None = None,
    ts=None,
) -> dict[str, str | int | float]:
    """A one-row-per-lunar-day CSV record including in-day events as text."""

    event_text = " | ".join(
        f"{event.phase.machine_name} {event.phase.name_zh} "
        f"age={event.age_days:.8f}d; "
        f"{format_dual_time(event.instant, timezone=timezone, ts=ts)}"
        for event in day.events
    )
    return {
        "month_number": day.month_number,
        "day": day.day,
        "label": day.label,
        "age_start_days": repr(day.age_start_days),
        "age_end_days": repr(day.age_end_days),
        "duration_seconds": f"{day.duration_seconds:.3f}",
        "start_times": format_dual_time(day.start, timezone=timezone, ts=ts),
        "end_times": format_dual_time(day.end, timezone=timezone, ts=ts),
        "event_count": len(day.events),
        "events": event_text,
    }


__all__ = [
    "day_to_csv_row",
    "day_to_dict",
    "event_to_csv_row",
    "event_to_dict",
    "moment_to_dict",
    "month_to_dict",
    "time_to_dict",
]
