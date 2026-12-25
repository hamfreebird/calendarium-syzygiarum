from __future__ import annotations

from datetime import UTC, datetime, timezone

import pytest

from syzygiarum import Instant, TimeInputError, UnsupportedTimeScaleError
from syzygiarum.timeutil import (
    TimeScale,
    format_dual_time,
    format_instant,
    to_instant,
    utc_is_available,
)


def test_instant_roundtrip_and_arithmetic():
    instant = Instant.from_tt_jd(2451545.0)
    assert instant.tt_seconds == 0.0
    assert instant.tt_jd == pytest.approx(2451545.0, abs=1e-12)
    assert instant.add_seconds(86400.0).days_since(instant) == pytest.approx(1.0)
    assert Instant.from_tt_jd(2460000.25).tt_jd == pytest.approx(2460000.25)


def test_time_scale_parse():
    assert TimeScale.parse("tt") is TimeScale.TT
    assert TimeScale.parse("TAI") is TimeScale.TAI
    with pytest.raises(UnsupportedTimeScaleError):
        TimeScale.parse("TDB")


def test_explicit_labels_roundtrip(ts):
    tt = to_instant("2000-01-06T18:14:42.298 TT", ts=ts)
    utc = to_instant("2000-01-06T18:13:38.114 UTC", ts=ts)
    tai = to_instant("2000-01-06T18:14:10.114 TAI", ts=ts)
    assert tt.tt_jd == pytest.approx(utc.tt_jd, abs=1e-9)
    assert tt.tt_jd == pytest.approx(tai.tt_jd, abs=1e-9)
    assert format_instant(tt, scale="TT", precision=3, ts=ts) == "2000-01-06T18:14:42.298 TT"
    assert format_instant(tt, scale="UTC", precision=3, ts=ts) == "2000-01-06T18:13:38.114 UTC"
    assert format_instant(tt, scale="TAI", precision=3, ts=ts) == "2000-01-06T18:14:10.114 TAI"


def test_seconds_rounding_half_up(ts):
    instant = to_instant("2000-01-06T18:14:42.6 TT", ts=ts)
    assert format_instant(instant, scale="TT", ts=ts) == "2000-01-06T18:14:43 TT"
    assert format_instant(instant, scale="TT", precision=1, ts=ts) == "2000-01-06T18:14:42.6 TT"


def test_tt_formatting_handles_expanded_years(ts):
    # Loading an external DE441 kernel must be able to report coverage even
    # when its endpoints lie outside datetime/strftime's year range.
    early = ts.tt(-13200, 5, 6, 6)
    late = ts.tt(17191, 6, 7, 8)
    early_instant = Instant((early.tt - 2451545.0) * 86400.0)
    late_instant = Instant((late.tt - 2451545.0) * 86400.0)
    assert format_instant(early_instant, scale="TT", resolution="second", ts=ts) == "-13200-05-06T06:00:00 TT"
    assert format_instant(late_instant, scale="TT", resolution="second", ts=ts) == "+17191-06-07T08:00:00 TT"


def test_adaptive_publication_precision_boundary(ts):
    before = to_instant("1599-12-31T23:59:59.6 TT", ts=ts)
    at_boundary = to_instant("1600-01-01T00:00:00 TT", ts=ts)
    assert format_instant(before, scale="TT", ts=ts) == "1600-01-01T00:00 TT"
    assert format_dual_time(before, ts=ts) == "1600-01-01T00:00 TT"
    assert format_instant(before, scale="TT", resolution="second", ts=ts) == "1600-01-01T00:00:00 TT"
    assert format_instant(at_boundary, scale="TT", ts=ts) == "1600-01-01T00:00:00 TT"
    assert format_dual_time(at_boundary, ts=ts) == "1600-01-01T00:00:00 TT"
    # UTC is unavailable for these pre-1972 dates; the minute policy is TT/TAI.
    earlier = to_instant("1599-06-01T12:34:56.7 TT", ts=ts)
    assert format_instant(earlier, scale="TT", ts=ts) == "1599-06-01T12:35 TT"
    assert format_instant(earlier, scale="TAI", ts=ts) == "1599-06-01T12:34 TAI"
    with pytest.raises(ValueError, match="precision"):
        format_instant(earlier, scale="TT", precision=3, ts=ts)


def test_explicit_minute_resolution_for_modern_utc_and_zone(ts):
    instant = to_instant("2024-01-01T12:34:56 UTC", ts=ts)
    assert format_instant(instant, scale="TT", resolution="minute", ts=ts) == ("2024-01-01T12:36 TT")
    assert format_instant(instant, scale="TAI", resolution="minute", ts=ts) == ("2024-01-01T12:36 TAI")
    assert format_instant(instant, scale="UTC", resolution="minute", ts=ts) == ("2024-01-01T12:35 UTC")
    assert format_dual_time(instant, resolution="minute", ts=ts) == (
        "2024-01-01T12:36 TT；2024-01-01T12:35 UTC"
    )
    assert (
        format_instant(instant, timezone="Asia/Shanghai", resolution="minute", ts=ts)
        == "2024-01-01T20:35+08:00 Asia/Shanghai"
    )


def test_utc_definition_boundary(ts):
    boundary = to_instant("1972-01-01T00:00:00 UTC", ts=ts)
    assert utc_is_available(boundary)
    assert format_instant(boundary, scale="TT", ts=ts) == "1972-01-01T00:00:42 TT"
    assert format_instant(boundary, scale="TAI", ts=ts) == "1972-01-01T00:00:10 TAI"
    assert not utc_is_available(boundary.add_seconds(-1.0))


def test_utc_before_1972_is_rejected(ts):
    with pytest.raises(UnsupportedTimeScaleError):
        to_instant("1971-12-31T23:59:59 UTC", ts=ts)
    with pytest.raises(UnsupportedTimeScaleError):
        to_instant(datetime(1900, 1, 1, tzinfo=UTC), ts=ts)
    with pytest.raises(UnsupportedTimeScaleError):
        format_instant(to_instant("1900-01-01T00:00:00 TT", ts=ts), scale="UTC", ts=ts)
    # TT remains available for the entire ephemeris interval.
    instant = to_instant("1900-01-01T00:00:00 TT", ts=ts)
    assert format_dual_time(instant, ts=ts) == "1900-01-01T00:00:00 TT"


def test_leap_second_is_real_and_formatted(ts):
    instant = to_instant("2016-12-31T23:59:60 UTC", ts=ts)
    assert format_instant(instant, scale="UTC", ts=ts) == "2016-12-31T23:59:60 UTC"
    assert format_instant(instant, scale="TT", ts=ts) == "2017-01-01T00:01:08 TT"
    assert format_instant(instant, scale="TAI", ts=ts) == "2017-01-01T00:00:36 TAI"
    assert (
        format_dual_time(instant, timezone="Asia/Shanghai", ts=ts)
        == "2017-01-01T00:01:08 TT；2016-12-31T23:59:60 UTC；"
        "2017-01-01T07:59:60+08:00 Asia/Shanghai"
    )
    with pytest.raises(TimeInputError):
        to_instant("2020-01-01T23:59:60 UTC", ts=ts)


def test_utc_offset_and_bracket_zone_forms(ts):
    expected = to_instant("2000-01-06T18:13:38 UTC", ts=ts)
    assert to_instant("2000-01-07T02:13:38+08:00", ts=ts) == expected
    assert to_instant("2000-01-07T02:13:38[Asia/Shanghai]", ts=ts) == expected
    aware = datetime(2000, 1, 7, 2, 13, 38, tzinfo=timezone(__import__("datetime").timedelta(hours=8)))
    assert to_instant(aware, ts=ts) == expected
    assert format_instant(expected, timezone="Asia/Shanghai", ts=ts) == (
        "2000-01-07T02:13:38+08:00 Asia/Shanghai"
    )


def test_naive_input_requires_scale_or_timezone(ts):
    with pytest.raises(TimeInputError):
        to_instant("2000-01-07T02:13:38", ts=ts)
    with pytest.raises(TimeInputError):
        to_instant(datetime(2000, 1, 7, 2, 13, 38), ts=ts)
    as_tt = to_instant("2000-01-07T00:00:00", scale="TT", ts=ts)
    assert format_instant(as_tt, scale="TT", ts=ts) == "2000-01-07T00:00:00 TT"
    as_local = to_instant("2000-01-07T02:13:38", timezone="Asia/Shanghai", ts=ts)
    assert format_instant(as_local, scale="UTC", ts=ts) == "2000-01-06T18:13:38 UTC"


def test_nonexistent_and_ambiguous_local_times_are_rejected(ts):
    with pytest.raises(TimeInputError, match="does not exist"):
        to_instant("2024-03-10T02:30:00[America/New_York]", ts=ts)
    with pytest.raises(TimeInputError, match="ambiguous"):
        to_instant("2024-11-03T01:30:00[America/New_York]", ts=ts)


def test_timezone_local_display(ts):
    instant = to_instant("2024-07-01T12:00:00 UTC", ts=ts)
    assert format_instant(instant, timezone="America/New_York", ts=ts) == (
        "2024-07-01T08:00:00-04:00 America/New_York"
    )
    assert format_dual_time(instant, timezone="Asia/Shanghai", ts=ts).endswith(
        "2024-07-01T20:00:00+08:00 Asia/Shanghai"
    )
    with pytest.raises(UnsupportedTimeScaleError):
        format_dual_time(to_instant("1900-01-01T00:00:00 TT", ts=ts), timezone="Asia/Shanghai", ts=ts)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "2000-01-01 00:00:00",
        "2000-01-01T00:00:00 XYZ",
        "2000-13-01T00:00:00 TT",
        "2000-01-01T25:00:00 TT",
        "2000-01-01T00:00:60 TT",
        "2000-01-01T00:00:00 TAI+08:00",
        "2000-01-01T00:00:00[No/Such_Zone]",
    ],
)
def test_malformed_time_strings_are_rejected(text, ts):
    with pytest.raises(TimeInputError):
        to_instant(text, ts=ts)
