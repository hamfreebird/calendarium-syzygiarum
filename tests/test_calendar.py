from __future__ import annotations

import math

import pytest

from syzygiarum import (
    REFERENCE_INSTANT,
    CalendarMoment,
    EphemerisRangeError,
    Instant,
    LunarDateError,
    LunarDay,
    Month,
    MonthEvent,
    MoonPhase,
    format_dual_time,
)


def test_reference_new_moon_is_month_zero(calendar):
    assert calendar.reference_text == "2000-01-01T00:00:00 TT"
    m0 = calendar.new_moon(0)
    previous = calendar.new_moon(-1)
    assert previous.tt_seconds < REFERENCE_INSTANT.tt_seconds <= m0.tt_seconds
    assert format_dual_time(m0, ts=calendar.ts) == ("2000-01-06T18:14:42 TT；2000-01-06T18:13:38 UTC")
    assert calendar.reference_new_moon == m0


def test_month_zero_follows_real_phases_and_ceil_length(calendar):
    month = calendar.month(0)
    assert isinstance(month, Month)
    assert month.label == "M0"
    assert month.length_seconds == pytest.approx(
        calendar.new_moon(1).tt_seconds - calendar.new_moon(0).tt_seconds
    )
    assert month.length_days == pytest.approx(29.784464234486222, abs=1e-9)
    assert month.day_count == math.ceil(month.length_days) == 30
    assert month.length_days != 29.0 and month.length_days != 30.0
    assert [event.phase for event in month.events] == [
        MoonPhase.NEW_MOON,
        MoonPhase.FIRST_QUARTER,
        MoonPhase.FULL_MOON,
        MoonPhase.LAST_QUARTER,
    ]
    assert month.events[0].instant == month.start
    # A mean synodic month would not reproduce these real event times.
    assert month.length_days != pytest.approx(29.530588861, abs=0.01)


def test_day_intervals_are_contiguous_left_closed_and_cover_month(calendar):
    month = calendar.month(0)
    days = month.days()
    assert len(days) == 30
    assert days[0].start == month.start
    assert days[-1].end == month.end
    assert days[0].age_start_days == 0.0
    for index, day in enumerate(days, start=1):
        assert isinstance(day, LunarDay)
        assert (day.month_number, day.day) == (0, index)
        assert day.age_start_days == index - 1
        assert day.age_end_days == (float(index) if index < 30 else month.length_days)
        assert day.start.tt_seconds == pytest.approx(month.start.tt_seconds + (index - 1) * 86400.0)
        if index < 30:
            assert day.duration_seconds == pytest.approx(86400.0)
            assert day.age_end_days == index
        else:
            assert 0.0 < day.duration_seconds < 86400.0
        if index > 1:
            assert day.start == days[index - 2].end
    with pytest.raises(LunarDateError):
        month.day(0)
    with pytest.raises(LunarDateError):
        month.day(31)


def test_left_closed_right_open_at_day_week_and_month_boundaries(calendar):
    month = calendar.month(0)
    day2 = calendar.day(0, 2)
    exact = Instant(day2.start.tt_seconds)
    just_before = Instant(day2.start.tt_seconds - 1e-4)
    assert calendar.at(exact).label == "M0-D2"
    assert calendar.at(exact).day == 2
    assert calendar.at(just_before).label == "M0-D1"
    # One month and the next month share an exact boundary, in that order.
    assert calendar.at(month.end).label == "M1-D1"
    assert calendar.at(Instant(month.end.tt_seconds - 1e-4)).label == "M0-D30"
    assert calendar.at(month.start).label == "M0-D1"
    assert calendar.at(Instant(month.start.tt_seconds - 1e-4)).label == "M-1-D30"
    assert calendar.at("2000-01-07T00:00:00 TT").label == "M0-D1"


def test_calendar_moment_contains_exact_age_and_day_events(calendar):
    month = calendar.month(0)
    full = next(e for e in month.events if e.phase is MoonPhase.FULL_MOON)
    moment = calendar.at(full.instant)
    assert isinstance(moment, CalendarMoment)
    assert moment.label == "M0-D15"
    assert moment.month_number == 0 and moment.day == 15
    assert moment.age_days == pytest.approx(full.age_days, abs=1e-10)
    assert full.day == 15
    assert moment.events == (full,)
    assert calendar.day(0, 15).events == (full,)
    # Placing 望 on day 15 here is the result of 14.435... days, not a rule.
    assert 14.0 <= full.age_days < 15.0
    assert calendar.at(month.start).events[0].phase is MoonPhase.NEW_MOON


def test_each_event_maps_to_floor_age_plus_one(calendar):
    month = calendar.month(0)
    for event in month.events:
        expected = int(math.floor(event.age_days)) + 1
        assert event.day == expected
        assert event in month.day(event.day).events
    for day in month.days():
        for event in day.events:
            assert event.month_number == month.number
            assert day.age_start_days <= event.age_days < (day.age_end_days + 1e-12)


def test_quadrant_boundary_flapping_is_resolved_to_one_event(calendar):
    # Skyfield's integer phase index briefly flaps at this 2334 full moon;
    # the continuous-angle cleaner must leave exactly one 望 on day 16.
    month = calendar.month(4135)
    assert [event.phase for event in month.events] == [
        MoonPhase.NEW_MOON,
        MoonPhase.FIRST_QUARTER,
        MoonPhase.FULL_MOON,
        MoonPhase.LAST_QUARTER,
    ]
    full = month.events[2]
    assert format_dual_time(full.instant, ts=calendar.ts) == (
        "2334-05-19T19:14:54 TT；2334-05-19T19:13:45 UTC"
    )
    assert full.day == 16
    assert full.age_days == pytest.approx(15.286333114836, abs=1e-10)
    assert len(calendar.engine.phases_between(month.start, month.end)) == 3


def test_month_numbers_are_contiguous_and_end_at_next_true_new_moon(calendar):
    months = calendar.months(-2, 2)
    assert [month.number for month in months] == [-2, -1, 0, 1, 2]
    for left, right in zip(months, months[1:], strict=False):
        assert left.end == right.start == calendar.new_moon(right.number)
        assert left.length_days > 29.2 and left.length_days < 29.9
        assert left.day_count == math.ceil(left.length_days)
        assert left.events[0].phase is MoonPhase.NEW_MOON
        assert left.events[0].instant == left.start
    with pytest.raises(LunarDateError):
        calendar.months(1, 0)


def test_known_far_months_keep_stable_numbering(calendar):
    # These month numbers are pinned from the DE440, M0-based numbering.
    jan_1900 = calendar.month(-1237)
    assert format_dual_time(jan_1900.start, ts=calendar.ts) == "1900-01-01T13:51:56 TT"
    assert jan_1900.start < calendar.at("1900-01-15T00:00:00 TT").instant < jan_1900.end
    assert calendar.at("1900-01-15T00:00:00 TT").month_number == -1237
    dec_2100 = calendar.month(1248)
    assert calendar.at("2100-12-15T00:00:00 TT").month_number == 1248
    assert dec_2100.start < calendar.at("2100-12-15T00:00:00 TT").instant < dec_2100.end
    # A month can contain a full moon on day 14 or 16, never assumed 15.
    observed_days = set()
    for number in range(-12, 13):
        full = next(e for e in calendar.month(number).events if e.phase is MoonPhase.FULL_MOON)
        observed_days.add(full.day)
    assert 15 in observed_days or 16 in observed_days
    assert len(observed_days) >= 2


def test_first_and_last_complete_months_at_de440_edges(calendar):
    first = calendar.month(-5565)
    assert format_dual_time(first.start, ts=calendar.ts) == "1550-01-27T21:25 TT"
    assert format_dual_time(first.start, resolution="second", ts=calendar.ts) == "1550-01-27T21:25:18 TT"
    assert first.end == calendar.new_moon(-5564)
    last = calendar.month(8039)
    assert format_dual_time(last.start, ts=calendar.ts) == ("2649-12-25T18:56:48 TT；2649-12-25T18:55:38 UTC")
    assert format_dual_time(last.end, ts=calendar.ts) == ("2650-01-24T06:16:42 TT；2650-01-24T06:15:32 UTC")
    assert last.end == calendar.new_moon(8040)
    assert last.day_count == 30
    with pytest.raises(EphemerisRangeError):
        calendar.month(-5566)
    with pytest.raises(EphemerisRangeError):
        calendar.month(8040)
    closed = calendar.phases_between(last.start, last.end, include_end=True)
    assert len(closed) == 5
    assert (closed[-1].phase, closed[-1].month_number, closed[-1].day) == (
        MoonPhase.NEW_MOON,
        8040,
        1,
    )


def test_calendar_phase_search_includes_boundary_and_uses_month_events(calendar):
    month = calendar.month(0)
    inside = calendar.phases_between(month.start, month.end)
    assert [e.phase for e in inside] == [e.phase for e in month.events]
    assert all(isinstance(e, MonthEvent) for e in inside)
    closed = calendar.phases_between(month.start, month.end, include_end=True)
    assert len(closed) == 5
    assert closed[-1].phase is MoonPhase.NEW_MOON
    assert (closed[-1].month_number, closed[-1].day) == (1, 1)
    assert closed[-1].instant == calendar.new_moon(1)
    assert closed[-1].age_days == 0.0
    open_start = calendar.phases_between(month.start, month.end, include_start=False)
    assert len(open_start) == 3
    assert open_start[0].phase is MoonPhase.FIRST_QUARTER
    assert calendar.phases_between(month.start, month.start, include_start=False) == ()


def test_formatting_follows_standard_shape(calendar):
    day1 = calendar.day(0, 1)
    text = day1.format()
    assert text.startswith("M0-D1（月龄[0,1)日；朔 0.00000日（2000-01-06T18:14:42 TT；")
    assert calendar.day(0, 2).format() == "M0-D2（月龄[1,2)日）"
    day15 = calendar.day(0, 15).format()
    assert day15.startswith("M0-D15（月龄[14,15)日；望 14.43528日（")
    last = calendar.day(0, 30).format()
    assert last.startswith("M0-D30（月龄[29,29.78446)日）")
    with_events_off = day15
    assert "2000-01-21" in with_events_off


def test_repr_types_and_invalid_inputs(calendar):
    with pytest.raises(TypeError):
        calendar.month(True)
    with pytest.raises(TypeError):
        calendar.month(1.5)
    with pytest.raises(LunarDateError):
        calendar.month(0).day(True)
    with pytest.raises(LunarDateError):
        calendar.day(0, 0)
    with pytest.raises(ValueError):
        calendar.engine.phases_between(calendar.new_moon(1), calendar.new_moon(0))
