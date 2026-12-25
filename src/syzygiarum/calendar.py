"""The pure lunar-phase calendar: integer month numbers and month-age days."""

from __future__ import annotations

import math
import os
import threading
from datetime import datetime

from .astronomy import (
    MEAN_NEW_MOON_EPOCH_JD,
    MEAN_SYNODIC_MONTH_DAYS,
    REFERENCE_EPOCH_TT_SECONDS,
    EphemerisEngine,
    mean_new_moon_jd,
)
from .errors import EphemerisRangeError, LunarDateError
from .model import (
    CalendarMoment,
    Instant,
    LunarDay,
    Month,
    MonthEvent,
    MoonPhase,
    PhaseEvent,
)
from .timeutil import format_instant, to_instant

REFERENCE_INSTANT = Instant(REFERENCE_EPOCH_TT_SECONDS)
REFERENCE_TEXT = "2000-01-01T00:00:00 TT"
_DAY_BOUNDARY_EPSILON_SECONDS = 1e-7
# Independent root searches can differ by a fraction of a millisecond at the
# same new-moon transition.  A one-second exclusion zone prevents that
# numerical ambiguity from being mistaken for a new moon inside the month;
# the nearest non-new-moon events are many hours away.
_NEW_MOON_BOUNDARY_TOLERANCE_SECONDS = 1.0


def _checked_integer(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    return value


class LunarCalendar:
    """A strict pure lunar-phase calendar tied to one loaded JPL ephemeris.

    Months are numbered from **M0**, the first real new moon at or after
    2000-01-01T00:00:00 TT.  A month starts at a true new moon; day *n* is the
    half-open month-age interval ``[n-1, n)`` days.  No solar year, leap month
    or civil-midnight day boundary exists in this calendar.
    """

    def __init__(
        self,
        ephemeris_path: str | os.PathLike[str] | None = None,
        *,
        engine: EphemerisEngine | None = None,
        download: bool = True,
        ts=None,
        label: str | None = None,
    ) -> None:
        self.engine = engine or EphemerisEngine(ephemeris_path, download=download, ts=ts, label=label)
        self.ts = self.engine.ts
        self._lock = threading.RLock()
        self._new_moon_cache: dict[int, Instant] = {}
        self._new_moon_to_number: dict[Instant, int] = {}
        self._month_cache: dict[int, Month] = {}

        reference_event = self.engine.next_new_moon(REFERENCE_INSTANT, horizon_days=35.0)
        self.reference_new_moon: Instant = reference_event.instant
        self._new_moon_cache[0] = reference_event.instant
        self._new_moon_to_number[reference_event.instant] = 0
        self._mean_index0 = int(
            round((reference_event.instant.tt_jd - MEAN_NEW_MOON_EPOCH_JD) / MEAN_SYNODIC_MONTH_DAYS)
        )

    # ------------------------------------------------------------------
    # Provenance and reference epoch
    # ------------------------------------------------------------------

    @property
    def info(self):
        return self.engine.info

    @property
    def reference_text(self) -> str:
        return REFERENCE_TEXT

    # ------------------------------------------------------------------
    # New moons and months
    # ------------------------------------------------------------------

    def _new_moon_instant(self, month_number: int) -> Instant:
        number = _checked_integer(month_number, "month number")
        with self._lock:
            cached = self._new_moon_cache.get(number)
            if cached is not None:
                return cached
            mean_index = number + self._mean_index0
            try:
                seed = Instant.from_tt_jd(mean_new_moon_jd(mean_index))
            except (OverflowError, ValueError) as exc:
                raise EphemerisRangeError(
                    f"month number M{number} is too far outside the ephemeris range"
                ) from exc
            event = self.engine.nearest_new_moon(seed, half_window_days=5.0, fallback_half_window_days=12.0)
            instant = event.instant
            collision = self._new_moon_to_number.get(instant)
            if collision is not None and collision != number:
                raise EphemerisRangeError(
                    "the supplied ephemeris cannot be mapped one-to-one to month numbers "
                    f"(M{collision} and M{number} resolved to the same new moon)"
                )
            self._new_moon_cache[number] = instant
            self._new_moon_to_number[instant] = number
            return instant

    def new_moon(self, month_number: int) -> Instant:
        """Return the exact true new-moon instant that starts ``M<month_number>``."""

        return self._new_moon_instant(month_number)

    def month(self, month_number: int) -> Month:
        """Build (or return cached) month metadata for ``M<month_number>``."""

        number = _checked_integer(month_number, "month number")
        with self._lock:
            cached = self._month_cache.get(number)
            if cached is not None:
                return cached
            start = self._new_moon_instant(number)
            end = self._new_moon_instant(number + 1)
            length_seconds = end.tt_seconds - start.tt_seconds
            if length_seconds <= 0:
                raise EphemerisRangeError(
                    f"non-positive interval between the new moons of M{number} and M{number + 1}"
                )

            raw_interior = self.engine.phases_between(start, end, include_start=False, include_end=False)
            # Root searches with different endpoints can assign the same true
            # new-moon instant a value a few tenths of a millisecond apart.
            # Ignore any new-moon root from the padded interior search at the
            # month boundaries: start/end are already the canonical new moons.
            interior = tuple(
                event
                for event in raw_interior
                if event.phase is not MoonPhase.NEW_MOON
                and start.tt_seconds + _NEW_MOON_BOUNDARY_TOLERANCE_SECONDS
                < event.instant.tt_seconds
                < end.tt_seconds - _NEW_MOON_BOUNDARY_TOLERANCE_SECONDS
            )
            low_level_events: tuple[PhaseEvent, ...] = (
                PhaseEvent(MoonPhase.NEW_MOON, start),
                *interior,
            )
            expected = [
                MoonPhase.NEW_MOON,
                MoonPhase.FIRST_QUARTER,
                MoonPhase.FULL_MOON,
                MoonPhase.LAST_QUARTER,
            ]
            actual = [event.phase for event in low_level_events]
            if actual != expected:
                raise EphemerisRangeError(
                    f"M{number} did not contain the expected four phase events "
                    f"(found {[phase.name_zh for phase in actual]}); the real phase times "
                    "could not be resolved consistently"
                )

            length_days = length_seconds / 86400.0
            day_count = int(math.ceil(length_days))
            month_events: list[MonthEvent] = []
            for event in low_level_events:
                age_days = (event.instant.tt_seconds - start.tt_seconds) / 86400.0
                # Age 0 (the new moon itself) is day 1.  At any later exact
                # integer age, floor(age)+1 is the next day by definition.
                day = int(math.floor(age_days + _DAY_BOUNDARY_EPSILON_SECONDS / 86400.0)) + 1
                if day < 1 or day > day_count:
                    raise EphemerisRangeError(
                        f"M{number} phase {event.phase.name_zh} has non-calendar age {age_days}"
                    )
                month_events.append(
                    MonthEvent(
                        phase=event.phase,
                        instant=event.instant,
                        month_number=number,
                        age_days=age_days,
                        day=day,
                    )
                )

            result = Month(
                number=number,
                start=start,
                end=end,
                length_days=length_days,
                day_count=day_count,
                events=tuple(month_events),
            )
            self._month_cache[number] = result
            return result

    def day(self, month_number: int, day_number: int) -> LunarDay:
        """Return the half-open interval for the lunar date ``M<month>-D<day>``."""

        return self.month(month_number).day(day_number)

    def months(self, first: int, last: int) -> tuple[Month, ...]:
        """Return complete months from ``M<first>`` through ``M<last>`` inclusive."""

        first = _checked_integer(first, "first month number")
        last = _checked_integer(last, "last month number")
        if last < first:
            raise LunarDateError("last month number must not precede first month number")
        return tuple(self.month(number) for number in range(first, last + 1))

    # ------------------------------------------------------------------
    # Instant -> lunar date
    # ------------------------------------------------------------------

    def _coerce_instant(self, value: Instant | datetime | str) -> Instant:
        return value if isinstance(value, Instant) else to_instant(value, ts=self.ts)

    def at(self, instant: Instant | datetime | str) -> CalendarMoment:
        """Convert a timestamp to its lunar date, exact age and in-day events."""

        instant = self._coerce_instant(instant)
        self.engine.require_in_coverage(instant)

        mean_index = math.floor((instant.tt_jd - MEAN_NEW_MOON_EPOCH_JD) / MEAN_SYNODIC_MONTH_DAYS)
        estimate = mean_index - self._mean_index0
        last_error: EphemerisRangeError | None = None
        with self._lock:
            # The mean polynomial differs from a true new moon by <0.60 days
            # throughout DE440, so the containing month is within one step of
            # the floor estimate; +/-2 is a generous, still-bounded safeguard.
            for delta in (0, 1, -1, 2, -2):
                candidate = estimate + delta
                try:
                    start = self._new_moon_instant(candidate)
                    end = self._new_moon_instant(candidate + 1)
                except EphemerisRangeError as exc:
                    last_error = exc
                    continue
                if start.tt_seconds <= instant.tt_seconds < end.tt_seconds:
                    month_info = self.month(candidate)
                    age_seconds = instant.tt_seconds - month_info.start.tt_seconds
                    # The tiny epsilon only resolves float rounding at a
                    # boundary constructed as start + n*86400 s.  It is far
                    # below the astronomical model's timing precision.
                    day_index = int(math.floor((age_seconds + _DAY_BOUNDARY_EPSILON_SECONDS) / 86400.0))
                    day_index = max(0, min(month_info.day_count - 1, day_index))
                    day_info = month_info.day(day_index + 1)
                    return CalendarMoment(
                        instant=instant,
                        lunar_day=day_info,
                        age_days=age_seconds / 86400.0,
                    )
        detail = f" Last range detail: {last_error}" if last_error is not None else ""
        raise EphemerisRangeError(
            f"{format_instant(instant, scale='TT', ts=self.ts)} does not fall inside any "
            "complete lunar month available from the loaded ephemeris. "
            f"Usable ephemeris interval: [{self.info.coverage_start_tt_text}, "
            f"{self.info.coverage_end_tt_text}].{detail}"
        )

    # ------------------------------------------------------------------
    # Calendar-aware phase events
    # ------------------------------------------------------------------

    def phases_between(
        self,
        start: Instant | datetime | str,
        end: Instant | datetime | str,
        *,
        include_start: bool = True,
        include_end: bool = False,
    ) -> tuple[MonthEvent, ...]:
        """Return canonical month events in a (by default left-closed) interval.

        Unlike the low-level :meth:`EphemerisEngine.phases_between`, the
        default here includes a transition exactly at ``start`` because the
        calendar's date intervals are left-closed.  Month/day/age annotations
        come from the same cached month object used by :meth:`month` and
        :meth:`day`.
        """

        start_instant = self._coerce_instant(start)
        end_instant = self._coerce_instant(end)
        self.engine.require_in_coverage(start_instant)
        self.engine.require_in_coverage(end_instant)
        if end_instant < start_instant:
            raise ValueError("phase search end precedes start")

        month_number = self.at(start_instant).month_number
        selected: list[MonthEvent] = []
        last_month: Month | None = None
        while True:
            current = self.month(month_number)
            last_month = current
            for event in current.events:
                value = event.instant.tt_seconds
                after_start = (
                    value >= start_instant.tt_seconds if include_start else value > start_instant.tt_seconds
                )
                before_end = (
                    value <= end_instant.tt_seconds if include_end else value < end_instant.tt_seconds
                )
                if after_start and before_end:
                    selected.append(event)
            if current.end.tt_seconds >= end_instant.tt_seconds:
                break
            month_number += 1
        # A left-closed/right-closed request whose right edge is exactly the
        # next new moon also includes that transition, which belongs to the
        # following month (day 1, age 0), not to this month's events array.
        if include_end and last_month is not None and last_month.end == end_instant:
            selected.append(
                MonthEvent(
                    phase=MoonPhase.NEW_MOON,
                    instant=end_instant,
                    month_number=last_month.number + 1,
                    age_days=0.0,
                    day=1,
                )
            )
        return tuple(selected)


__all__ = ["LunarCalendar", "REFERENCE_INSTANT", "REFERENCE_TEXT"]
