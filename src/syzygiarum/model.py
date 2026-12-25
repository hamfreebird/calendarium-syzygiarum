"""Value objects for instants, phase events, lunar months and lunar days."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from .errors import LunarDateError


@dataclass(frozen=True, order=True, slots=True)
class Instant:
    """A canonical Terrestrial Time (TT) instant.

    ``tt_seconds`` is measured from J2000.0 TT (JD 2451545.0).  Storing
    seconds from a nearby fixed epoch, instead of a full Julian Date,
    preserves sub-millisecond resolution for lunar-age arithmetic.
    """

    tt_seconds: float

    def __post_init__(self) -> None:
        if isinstance(self.tt_seconds, bool) or not isinstance(self.tt_seconds, (int, float)):
            raise TypeError("tt_seconds must be a real number")
        value = float(self.tt_seconds)
        if not math.isfinite(value):
            raise ValueError("tt_seconds must be finite")
        object.__setattr__(self, "tt_seconds", value)

    @classmethod
    def from_tt_jd(cls, jd: float) -> Instant:
        return cls((float(jd) - 2451545.0) * 86400.0)

    @classmethod
    def from_tt_seconds(cls, tt_seconds: float) -> Instant:
        return cls(tt_seconds)

    @property
    def tt_jd(self) -> float:
        return 2451545.0 + self.tt_seconds / 86400.0

    def add_seconds(self, seconds: float) -> Instant:
        return Instant(self.tt_seconds + float(seconds))

    def seconds_since(self, earlier: Instant) -> float:
        return self.tt_seconds - earlier.tt_seconds

    def days_since(self, earlier: Instant) -> float:
        return self.seconds_since(earlier) / 86400.0


_PHASE_NAMES_ZH = {
    0: "朔",
    90: "上弦",
    180: "望",
    270: "下弦",
}


class MoonPhase(Enum):
    """The four geocentric apparent ecliptic-longitude-difference phases."""

    NEW_MOON = 0
    FIRST_QUARTER = 90
    FULL_MOON = 180
    LAST_QUARTER = 270

    @property
    def angle_degrees(self) -> int:
        return int(self.value)

    @property
    def name_zh(self) -> str:
        return _PHASE_NAMES_ZH[int(self.value)]

    @property
    def machine_name(self) -> str:
        return self.name.lower()

    @classmethod
    def from_degrees(cls, angle: int) -> MoonPhase:
        try:
            return cls(angle % 360)
        except ValueError as exc:
            raise ValueError(f"{angle!r} is not one of 0, 90, 180, 270 degrees") from exc

    @classmethod
    def from_index(cls, index: int) -> MoonPhase:
        try:
            return cls((int(index) % 4) * 90)
        except ValueError as exc:  # pragma: no cover - modulo keeps the domain valid
            raise ValueError(f"invalid moon-phase index {index!r}") from exc


@dataclass(frozen=True, slots=True)
class PhaseEvent:
    """A low-level phase event: a phase and its exact TT instant."""

    phase: MoonPhase
    instant: Instant

    def __str__(self) -> str:
        from .timeutil import format_dual_time

        return f"{self.phase.name_zh}（{format_dual_time(self.instant)}）"


@dataclass(frozen=True, slots=True)
class MonthEvent:
    """A phase event placed in its lunar month and lunar day."""

    phase: MoonPhase
    instant: Instant
    month_number: int
    age_days: float
    day: int

    def format(
        self,
        *,
        age_decimals: int = 5,
        timezone: str | None = None,
        include_time: bool = True,
    ) -> str:
        from .timeutil import format_dual_time

        text = f"{self.phase.name_zh} {self.age_days:.{age_decimals}f}日"
        if include_time:
            text += f"（{format_dual_time(self.instant, timezone=timezone)}）"
        return text

    def __str__(self) -> str:
        return self.format()


def _trimmed_decimal(value: float, decimals: int) -> str:
    text = f"{value:.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


@dataclass(frozen=True, slots=True)
class LunarDay:
    """One lunar date: a left-closed, right-open month-age interval."""

    month_number: int
    day: int
    start: Instant
    end: Instant
    age_start_days: float
    age_end_days: float
    events: tuple[MonthEvent, ...]

    @property
    def label(self) -> str:
        return f"M{self.month_number}-D{self.day}"

    @property
    def duration_seconds(self) -> float:
        return self.end.tt_seconds - self.start.tt_seconds

    @property
    def duration_days(self) -> float:
        return self.duration_seconds / 86400.0

    def age_interval_text(self, *, decimals: int = 5) -> str:
        lower = _trimmed_decimal(self.age_start_days, decimals)
        if abs(self.age_end_days - self.day) < 1e-10:
            upper = str(self.day)
        else:
            upper = _trimmed_decimal(self.age_end_days, decimals)
        return f"[{lower},{upper})"

    def format(
        self,
        *,
        age_decimals: int = 5,
        timezone: str | None = None,
        include_event_times: bool = True,
    ) -> str:
        """Format in the standard ``M<month>-D<day>（月龄[from,to)日；事件）`` form."""

        text = f"{self.label}（月龄{self.age_interval_text(decimals=age_decimals)}日"
        for event in self.events:
            text += "；" + event.format(
                age_decimals=age_decimals,
                timezone=timezone,
                include_time=include_event_times,
            )
        return text + "）"

    def __str__(self) -> str:
        return self.format()


@dataclass(frozen=True, slots=True)
class Month:
    """A real-new-moon-to-real-new-moon lunar month."""

    number: int
    start: Instant
    end: Instant
    length_days: float
    day_count: int
    events: tuple[MonthEvent, ...]

    @property
    def label(self) -> str:
        return f"M{self.number}"

    @property
    def length_seconds(self) -> float:
        return self.end.tt_seconds - self.start.tt_seconds

    def day(self, day: int) -> LunarDay:
        if isinstance(day, bool) or not isinstance(day, int):
            raise LunarDateError("lunar day must be an integer")
        if not 1 <= day <= self.day_count:
            raise LunarDateError(f"M{self.number} has days 1 through {self.day_count}; got D{day}")
        start_offset = (day - 1) * 86400.0
        if day < self.day_count:
            end_offset = day * 86400.0
            age_end = float(day)
        else:
            end_offset = self.length_seconds
            age_end = self.length_days
        events_here = tuple(event for event in self.events if event.day == day)
        return LunarDay(
            month_number=self.number,
            day=day,
            start=Instant(self.start.tt_seconds + start_offset),
            end=Instant(self.start.tt_seconds + end_offset),
            age_start_days=float(day - 1),
            age_end_days=age_end,
            events=events_here,
        )

    def days(self) -> tuple[LunarDay, ...]:
        return tuple(self.day(day) for day in range(1, self.day_count + 1))

    def format(
        self,
        *,
        age_decimals: int = 5,
        timezone: str | None = None,
        include_table_header: bool = True,
    ) -> str:
        lines: list[str] = []
        if include_table_header:
            lines.append(
                f"{self.label}（月长 {self.length_days:.8f} 日＝{self.length_days * 86400:.3f} 秒，"
                f"月内 {self.day_count} 日）"
            )
        lines.extend(day.format(age_decimals=age_decimals, timezone=timezone) for day in self.days())
        return "\n".join(lines)

    def __str__(self) -> str:
        return self.format()


@dataclass(frozen=True, slots=True)
class CalendarMoment:
    """The lunar date and exact age corresponding to one instant."""

    instant: Instant
    lunar_day: LunarDay
    age_days: float

    @property
    def month_number(self) -> int:
        return self.lunar_day.month_number

    @property
    def day(self) -> int:
        return self.lunar_day.day

    @property
    def label(self) -> str:
        return self.lunar_day.label

    @property
    def events(self) -> tuple[MonthEvent, ...]:
        return self.lunar_day.events

    def format(self, *, age_decimals: int = 5) -> str:
        return f"{self.label}（月龄{self.age_days:.{age_decimals}f}日）"

    def __str__(self) -> str:
        return self.format()


__all__ = [
    "CalendarMoment",
    "Instant",
    "LunarDay",
    "Month",
    "MonthEvent",
    "MoonPhase",
    "PhaseEvent",
]
