"""TT, TAI and post-1972 UTC handling for :mod:`syzygiarum`.

The calendar's canonical instant is Terrestrial Time (TT), stored as seconds
from J2000.0 TT (JD 2451545.0).  TT is continuous and is available throughout
the DE440 interval.  TAI is TT - 32.184 s.  UTC is deliberately made available
only from 1972-01-01, when the current integral-leap-second system began.

The default publication resolution is adaptive: seconds from
1600-01-01T00:00:00 TT onward, minutes before that.  The second-level choice
from 1600 onward is supported by the DE441 cross-check documented in
``docs/accuracy.md``; the surviving pre-1600 range uses the stricter-safe
minute display.  Raw technical formatting can request seconds explicitly.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime, timedelta, tzinfo
from enum import StrEnum
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from skyfield.api import load
from skyfield.timelib import Timescale, compute_calendar_date

from .errors import TimeInputError, UnsupportedTimeScaleError
from .model import Instant

J2000_TT_JD = 2451545.0
SECONDS_PER_DAY = 86400.0
TT_MINUS_TAI_SECONDS = 32.184
UTC_DEFINED_FROM_TEXT = "1972-01-01T00:00:00 UTC"
UTC_START_TT_SECONDS = -883655957.816
_UTC_BOUNDARY_EPSILON = 1e-4
SECONDS_PUBLICATION_START_TEXT = "1600-01-01T00:00:00 TT"
SECONDS_PUBLICATION_START_TT_SECONDS = -12622824000.0


class TimeScale(StrEnum):
    """Supported time scales."""

    TT = "TT"
    TAI = "TAI"
    UTC = "UTC"

    @classmethod
    def parse(cls, value: TimeScale | str) -> TimeScale:
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).strip().upper())
        except ValueError as exc:
            raise UnsupportedTimeScaleError(f"unknown time scale {value!r}; expected TT, TAI or UTC") from exc


class TimeResolution(StrEnum):
    """Textual time resolution, including the standard's adaptive policy."""

    AUTO = "auto"
    SECOND = "second"
    MINUTE = "minute"

    @classmethod
    def parse(cls, value: TimeResolution | str) -> TimeResolution:
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).strip().lower())
        except ValueError as exc:
            raise ValueError(f"unknown time resolution {value!r}; expected auto, second or minute") from exc


def publication_resolution_seconds(instant: Instant) -> int:
    """Official default text resolution for *instant*: 1 s from 1600, else 60 s."""

    if not isinstance(instant, Instant):
        raise TypeError("publication_resolution_seconds expects an Instant")
    if instant.tt_seconds >= SECONDS_PUBLICATION_START_TT_SECONDS:
        return 1
    return 60


@lru_cache(maxsize=1)
def default_timescale() -> Timescale:
    """Return the bundled-IERS Skyfield timescale used by default."""

    return load.timescale()


def _timescale(ts: Timescale | None) -> Timescale:
    return ts if ts is not None else default_timescale()


def utc_is_available(instant: Instant) -> bool:
    """Whether an instant is at or after the start of the modern UTC system."""

    return instant.tt_seconds >= UTC_START_TT_SECONDS - _UTC_BOUNDARY_EPSILON


def ensure_utc_available(instant: Instant) -> None:
    if not utc_is_available(instant):
        raise UnsupportedTimeScaleError(
            "UTC is not defined by this library before 1972-01-01T00:00:00 UTC; "
            "use TT (or TAI) for earlier instants"
        )


def instant_from_tt_jd(jd: float) -> Instant:
    return Instant.from_tt_jd(jd)


def _round_half_up_scaled(value: float, precision: int) -> tuple[int, int]:
    """Round *value* to *precision* decimal places, returning whole/fraction."""

    scale = 10**precision
    scaled = math.floor(value * scale + 0.5)
    whole, fraction = divmod(scaled, scale)
    return whole, fraction


def _zone(value: str | ZoneInfo | tzinfo) -> tzinfo:
    if isinstance(value, str):
        try:
            return ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise TimeInputError(f"unknown IANA time zone {value!r}") from exc
    if isinstance(value, tzinfo):
        return value
    raise TimeInputError("timezone must be an IANA zone name or a tzinfo object")


def _zone_label(zone: tzinfo) -> str:
    key = getattr(zone, "key", None)
    if key:
        return str(key)
    zone_name = getattr(zone, "zone", None)
    if zone_name:
        return str(zone_name)
    name = zone.tzname(None)
    return name or str(zone)


def _offset_text(offset: timedelta) -> str:
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    hours, rem = divmod(total, 3600)
    minutes, seconds = divmod(rem, 60)
    if seconds:
        return f"{sign}{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{sign}{hours:02d}:{minutes:02d}"


# A deliberately small, explicit grammar: no locale-dependent month names and
# no silently assumed timezone.  A timezone label or offset is mandatory.
_CIVIL_RE = re.compile(
    r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})"
    r"[T ](?P<hour>\d{2}):(?P<minute>\d{2})"
    r"(?::(?P<second>\d{2})(?:\.(?P<fraction>\d+))?)?$"
)
_SCALE_SUFFIX_RE = re.compile(r"\s+(TT|TAI|UTC)$", re.IGNORECASE)
_BRACKET_ZONE_RE = re.compile(r"^(?P<core>.*?)\[(?P<zone>[^\[\]]+)\]$")
_OFFSET_SUFFIX_RE = re.compile(r"(?P<offset>Z|[+-]\d{2}:\d{2})$", re.IGNORECASE)


def _parse_civil(text: str) -> tuple[int, int, int, int, int, float]:
    match = _CIVIL_RE.match(text.strip())
    if not match:
        raise TimeInputError(
            "invalid civil time; expected YYYY-MM-DDTHH:MM:SS with an explicit TT/TAI/UTC label or UTC offset"
        )
    year = int(match.group("year"))
    month = int(match.group("month"))
    day = int(match.group("day"))
    hour = int(match.group("hour"))
    minute = int(match.group("minute"))
    second_text = match.group("second") or "0"
    fraction_text = match.group("fraction")
    seconds = float(second_text + ("." + fraction_text if fraction_text else ""))
    # Let datetime perform ordinary calendar validation.  A leap second of 60
    # is checked separately against Skyfield's leap-second table.
    if seconds < 60:
        try:
            datetime(year, month, day, hour, minute, int(seconds))
        except ValueError as exc:
            raise TimeInputError(f"invalid civil time: {exc}") from exc
    else:
        try:
            datetime(year, month, day, hour, minute, 59)
        except ValueError as exc:
            raise TimeInputError(f"invalid civil date: {exc}") from exc
    return year, month, day, hour, minute, seconds


def _civil_from_datetime(value: datetime) -> tuple[int, int, int, int, int, float]:
    return (
        value.year,
        value.month,
        value.day,
        value.hour,
        value.minute,
        value.second + value.microsecond / 1_000_000.0,
    )


def _instant_from_fields(
    fields: tuple[int, int, int, int, int, float],
    scale: TimeScale,
    ts: Timescale,
) -> Instant:
    year, month, day, hour, minute, second = fields
    if scale is TimeScale.UTC:
        t = ts.utc(year, month, day, hour, minute, second)
        if second >= 60:
            _, leap_second = t.utc_datetime_and_leap_second()
            if int(leap_second) != 1:
                raise TimeInputError(
                    f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:06.3f} "
                    "is not an actual UTC leap second"
                )
        instant = Instant((t.tt - J2000_TT_JD) * SECONDS_PER_DAY)
        ensure_utc_available(instant)
        return instant
    if second >= 60:
        raise TimeInputError("seconds >= 60 are only valid for UTC leap seconds")
    if scale is TimeScale.TT:
        t = ts.tt(year, month, day, hour, minute, second)
    elif scale is TimeScale.TAI:
        t = ts.tai(year, month, day, hour, minute, second)
    else:  # pragma: no cover - TimeScale.parse prevents this
        raise UnsupportedTimeScaleError(f"unsupported time scale {scale!r}")
    return Instant((t.tt - J2000_TT_JD) * SECONDS_PER_DAY)


def _instant_from_datetime(value: datetime, ts: Timescale) -> Instant:
    utc_value = value.astimezone(UTC)
    return _instant_from_fields(_civil_from_datetime(utc_value), TimeScale.UTC, ts)


def _instant_from_local_fields(
    fields: tuple[int, int, int, int, int, float],
    zone: tzinfo,
    ts: Timescale,
) -> Instant:
    """Interpret civil fields as wall time in *zone*, rejecting DST gaps."""

    year, month, day, hour, minute, second = fields
    if second >= 60:
        raise TimeInputError("a leap-second local time is ambiguous; provide an explicit UTC label instead")
    microsecond = int(round((second - int(second)) * 1_000_000))
    naive = datetime(year, month, day, hour, minute, int(second), microsecond)
    candidate0 = naive.replace(tzinfo=zone, fold=0)
    candidate1 = naive.replace(tzinfo=zone, fold=1)
    utc0 = candidate0.astimezone(UTC)
    utc1 = candidate1.astimezone(UTC)
    round_trip = utc0.astimezone(zone).replace(tzinfo=None)
    if round_trip != naive:
        raise TimeInputError(
            f"local time {naive.isoformat()} does not exist in {_zone_label(zone)} (daylight-saving gap)"
        )
    if utc0 != utc1:
        raise TimeInputError(
            f"local time {naive.isoformat()} is ambiguous in {_zone_label(zone)}; "
            "provide UTC or a numeric UTC offset"
        )
    return _instant_from_fields(_civil_from_datetime(utc0), TimeScale.UTC, ts)


def to_instant(
    value: Instant | datetime | str,
    *,
    scale: TimeScale | str | None = None,
    timezone: str | tzinfo | None = None,
    ts: Timescale | None = None,
) -> Instant:
    """Convert a timestamp to the canonical TT :class:`Instant`.

    Strings must carry an explicit label (``TT``, ``TAI``, ``UTC``), a
    trailing ``Z``/numeric UTC offset, or an IANA zone in square brackets.
    A naive string or :class:`datetime.datetime` may instead use the ``scale``
    or ``timezone`` keyword.  There is no implicit local timezone.
    """

    timescale = _timescale(ts)
    if isinstance(value, Instant):
        return value
    scale_arg = TimeScale.parse(scale) if scale is not None else None

    if isinstance(value, datetime):
        if value.tzinfo is not None:
            if scale_arg is not None or timezone is not None:
                raise TimeInputError("scale/timezone arguments apply only to a naive datetime")
            return _instant_from_datetime(value, timescale)
        if timezone is not None and scale_arg is not None:
            raise TimeInputError("give either scale or timezone for a naive datetime, not both")
        fields = _civil_from_datetime(value)
        if scale_arg is not None:
            return _instant_from_fields(fields, scale_arg, timescale)
        if timezone is not None:
            return _instant_from_local_fields(fields, _zone(timezone), timescale)
        raise TimeInputError(
            "naive datetime has no timezone; pass scale='TT'/'TAI'/'UTC' or timezone='Area/City'"
        )

    if not isinstance(value, str):
        raise TimeInputError("time input must be an Instant, datetime, or string")

    text = value.strip()
    if not text:
        raise TimeInputError("empty time string")

    label: TimeScale | None = None
    label_match = _SCALE_SUFFIX_RE.search(text)
    if label_match:
        label = TimeScale.parse(label_match.group(1))
        text = text[: label_match.start()].rstrip()

    bracket_match = _BRACKET_ZONE_RE.match(text)
    bracket_zone: str | None = None
    if bracket_match:
        bracket_zone = bracket_match.group("zone").strip()
        text = bracket_match.group("core").strip()

    offset_seconds: int | None = None
    offset_match = _OFFSET_SUFFIX_RE.search(text)
    if offset_match:
        offset_raw = offset_match.group("offset").upper()
        text = text[: offset_match.start()].strip()
        if offset_raw == "Z":
            offset_seconds = 0
        else:
            sign = 1 if offset_raw[0] == "+" else -1
            off_hours = int(offset_raw[1:3])
            off_minutes = int(offset_raw[4:6])
            if off_minutes >= 60 or off_hours > 23:
                raise TimeInputError(f"invalid UTC offset {offset_raw!r}")
            offset_seconds = sign * (off_hours * 3600 + off_minutes * 60)

    fields = _parse_civil(text)
    modes = sum(
        [
            label is not None,
            bracket_zone is not None,
            offset_seconds is not None,
            scale_arg is not None,
            timezone is not None,
        ]
    )
    if modes > 1:
        raise TimeInputError(
            "time scale/offset/zone is over-specified; use exactly one of a TT/TAI/UTC "
            "label, a UTC offset, an IANA bracket zone, or the matching keyword"
        )

    if label is not None:
        return _instant_from_fields(fields, label, timescale)
    if scale_arg is not None:
        return _instant_from_fields(fields, scale_arg, timescale)
    if bracket_zone is not None:
        return _instant_from_local_fields(fields, _zone(bracket_zone), timescale)
    if timezone is not None:
        return _instant_from_local_fields(fields, _zone(timezone), timescale)
    if offset_seconds is not None:
        if offset_seconds == 0:
            return _instant_from_fields(fields, TimeScale.UTC, timescale)
        year, month, day, hour, minute, second = fields
        if second >= 60:
            raise TimeInputError(
                "a leap-second label with a non-zero UTC offset is not supported; express it in UTC or TT"
            )
        microsecond = int(round((second - int(second)) * 1_000_000))
        wall = datetime(year, month, day, hour, minute, int(second), microsecond)
        # Move from the local wall clock to UTC civil fields, then validate
        # the resulting UTC instant (including the 1972 lower boundary).
        utc_fields_datetime = wall - timedelta(seconds=offset_seconds)
        return _instant_from_fields(_civil_from_datetime(utc_fields_datetime), TimeScale.UTC, timescale)
    raise TimeInputError(
        "timestamp has no time scale; add a trailing TT/TAI/UTC label, Z or +HH:MM offset, or pass scale=..."
    )


def _tt_calendar_fields(whole_seconds: int, ts: Timescale) -> tuple[str, int, int, int]:
    # Format a TT calendar label without going through datetime/strftime,
    # whose year range stops at 1..9999.  External kernels such as DE441
    # legitimately cover years before 1 or after 9999, and loading one must
    # still be able to report its coverage.  Skyfield's compute_calendar_date
    # uses the proleptic Gregorian calendar when the cutoff is None (default).
    day_offset, seconds_of_day = divmod(whole_seconds + 43200, 86400)
    year_value, month_value, day_value = compute_calendar_date(
        int(J2000_TT_JD) + day_offset, getattr(ts, "julian_calendar_cutoff", None)
    )
    year, month, day = int(year_value), int(month_value), int(day_value)
    hour, remainder = divmod(seconds_of_day, 3600)
    minute, second = divmod(remainder, 60)
    if 0 <= year <= 9999:
        year_text = f"{year:04d}"
    elif year < 0:
        year_text = f"-{abs(year):04d}"
    else:
        year_text = f"+{year:04d}"
    return year_text, month, day, seconds_of_day


def _format_tt_like(
    seconds_since_j2000: float,
    *,
    precision: int,
    ts: Timescale,
    label: str,
) -> str:
    whole_seconds, fraction_units = _round_half_up_scaled(seconds_since_j2000, precision)
    year_text, month, day, seconds_of_day = _tt_calendar_fields(whole_seconds, ts)
    hour, remainder = divmod(seconds_of_day, 3600)
    minute, second = divmod(remainder, 60)
    body = f"{year_text}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"
    if precision:
        body += f".{fraction_units:0{precision}d}"
    return f"{body} {label}"


def _format_tt_minute_like(
    seconds_since_j2000: float,
    *,
    ts: Timescale,
    label: str,
) -> str:
    whole_minutes = math.floor(seconds_since_j2000 / 60.0 + 0.5)
    whole_seconds = int(whole_minutes * 60)
    year_text, month, day, seconds_of_day = _tt_calendar_fields(whole_seconds, ts)
    hour, minute = divmod(seconds_of_day // 60, 60)
    return f"{year_text}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d} {label}"


def _format_local_seconds(instant: Instant, zone: tzinfo, ts: Timescale) -> str:
    ensure_utc_available(instant)
    t = ts.tt_jd(instant.tt_jd)
    match = re.match(
        r"^(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})T"
        r"(?P<h>\d{2}):(?P<mi>\d{2}):(?P<s>\d{2})Z$",
        t.utc_iso(places=0),
    )
    if not match:
        raise TimeInputError("internal error: unexpected Skyfield UTC format")
    year, month, day = int(match["y"]), int(match["mo"]), int(match["d"])
    hour, minute, second = int(match["h"]), int(match["mi"]), int(match["s"])
    base = datetime(year, month, day, hour, minute, min(second, 59), tzinfo=UTC)
    local = base.astimezone(zone)
    offset = local.utcoffset() or timedelta(0)
    if second == 60:
        # At a UTC leap second, modern IANA offsets are whole minutes, so the
        # local wall-clock second is still :60.  Refuse exotic offsets whose
        # seconds would have to be redistributed.
        if int(offset.total_seconds()) % 60:
            raise TimeInputError(
                "cannot display a UTC leap second in a timezone with a non-whole-minute offset"
            )
        second_text = "60"
    else:
        second_text = f"{local.second:02d}"
    label = _zone_label(zone)
    return (
        f"{local.year:04d}-{local.month:02d}-{local.day:02d}"
        f"T{local.hour:02d}:{local.minute:02d}:{second_text}"
        f"{_offset_text(offset)} {label}"
    )


def _format_local_minutes(instant: Instant, zone: tzinfo, ts: Timescale) -> str:
    ensure_utc_available(instant)
    t = ts.tt_jd(instant.tt_jd)
    # utc_strftime rounds to the nearest minute when minutes are the smallest
    # field requested, and handles a leap-second boundary correctly.
    utc_minute_text = t.utc_strftime("%Y-%m-%dT%H:%M")
    utc_naive = datetime.strptime(utc_minute_text, "%Y-%m-%dT%H:%M")
    local = utc_naive.replace(tzinfo=UTC).astimezone(zone)
    offset = local.utcoffset() or timedelta(0)
    return (
        f"{local.year:04d}-{local.month:02d}-{local.day:02d}"
        f"T{local.hour:02d}:{local.minute:02d}{_offset_text(offset)} {_zone_label(zone)}"
    )


def format_instant(
    instant: Instant,
    *,
    scale: TimeScale | str = TimeScale.TT,
    timezone: str | tzinfo | None = None,
    precision: int = 0,
    resolution: TimeResolution | str = TimeResolution.AUTO,
    ts: Timescale | None = None,
) -> str:
    """Format an instant with an explicit time-scale or zone label.

    ``resolution='auto'`` follows the standard policy: seconds from
    1600-01-01T00:00:00 TT onward, minutes before that.  Pass
    ``resolution='second'`` for a technical/research seconds display outside
    that policy, or ``resolution='minute'`` to force minutes.  ``precision``
    is the number of decimal places after the second (0–6) and requires a
    second-resolution result.  When ``timezone`` is given, the result is local
    civil time and ``scale`` is ignored.  Local-time formatting supports
    whole-second or whole-minute precision only.
    """

    if not isinstance(instant, Instant):
        raise TimeInputError("format_instant expects an Instant")
    if isinstance(precision, bool) or not isinstance(precision, int) or not 0 <= precision <= 6:
        raise ValueError("precision must be an integer from 0 through 6")
    requested_resolution = TimeResolution.parse(resolution)
    if requested_resolution is TimeResolution.AUTO:
        resolution_seconds = publication_resolution_seconds(instant)
    elif requested_resolution is TimeResolution.SECOND:
        resolution_seconds = 1
    else:
        resolution_seconds = 60
    if resolution_seconds == 60 and precision != 0:
        raise ValueError(
            "precision > 0 is unavailable at minute resolution; use "
            "resolution='second' for a technical seconds display"
        )
    timescale = _timescale(ts)

    if timezone is not None:
        if resolution_seconds == 60:
            return _format_local_minutes(instant, _zone(timezone), timescale)
        if precision != 0:
            raise TimeInputError("local timezone formatting supports precision=0 only")
        return _format_local_seconds(instant, _zone(timezone), timescale)

    normalized_scale = TimeScale.parse(scale)
    if normalized_scale is TimeScale.UTC:
        ensure_utc_available(instant)
        if resolution_seconds == 60:
            return timescale.tt_jd(instant.tt_jd).utc_strftime("%Y-%m-%dT%H:%M UTC")
        text = timescale.tt_jd(instant.tt_jd).utc_iso(places=precision)
        return text[:-1] + " UTC"
    if normalized_scale is TimeScale.TAI:
        value = instant.tt_seconds - TT_MINUS_TAI_SECONDS
        if resolution_seconds == 60:
            return _format_tt_minute_like(value, ts=timescale, label="TAI")
        return _format_tt_like(value, precision=precision, ts=timescale, label="TAI")
    if resolution_seconds == 60:
        return _format_tt_minute_like(instant.tt_seconds, ts=timescale, label="TT")
    return _format_tt_like(instant.tt_seconds, precision=precision, ts=timescale, label="TT")


def format_dual_time(
    instant: Instant,
    *,
    timezone: str | tzinfo | None = None,
    precision: int = 0,
    resolution: TimeResolution | str = TimeResolution.AUTO,
    ts: Timescale | None = None,
) -> str:
    """Format TT and, when defined, UTC and an optional local civil time.

    This is the default publication format: for 1972 and later it includes
    both TT and UTC; earlier instants show TT only (unless a ``timezone`` is
    requested, which requires UTC and therefore raises before 1972).  Its
    default textual resolution is adaptive (seconds from 1600 TT, minutes
    before that); pass ``resolution='second'`` for a technical raw display.
    """

    requested_resolution = TimeResolution.parse(resolution)
    if requested_resolution is TimeResolution.AUTO:
        resolution_seconds = publication_resolution_seconds(instant)
    elif requested_resolution is TimeResolution.SECOND:
        resolution_seconds = 1
    else:
        resolution_seconds = 60
    effective_resolution = "second" if resolution_seconds == 1 else "minute"
    parts = [
        format_instant(
            instant,
            scale=TimeScale.TT,
            precision=precision,
            resolution=effective_resolution,
            ts=ts,
        )
    ]
    if utc_is_available(instant):
        parts.append(
            format_instant(
                instant,
                scale=TimeScale.UTC,
                precision=precision,
                resolution=effective_resolution,
                ts=ts,
            )
        )
    elif timezone is not None:
        ensure_utc_available(instant)
    if timezone is not None:
        parts.append(
            format_instant(
                instant,
                timezone=timezone,
                precision=0,
                resolution=effective_resolution,
                ts=ts,
            )
        )
    return "；".join(parts)


__all__ = [
    "J2000_TT_JD",
    "SECONDS_PUBLICATION_START_TEXT",
    "SECONDS_PUBLICATION_START_TT_SECONDS",
    "SECONDS_PER_DAY",
    "TT_MINUS_TAI_SECONDS",
    "UTC_DEFINED_FROM_TEXT",
    "UTC_START_TT_SECONDS",
    "TimeScale",
    "TimeResolution",
    "default_timescale",
    "ensure_utc_available",
    "format_dual_time",
    "format_instant",
    "publication_resolution_seconds",
    "to_instant",
    "utc_is_available",
]
