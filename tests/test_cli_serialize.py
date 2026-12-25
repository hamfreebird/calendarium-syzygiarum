from __future__ import annotations

import csv
import io
import json

import pytest

from syzygiarum.cli import main
from syzygiarum.serialize import day_to_dict, month_to_dict, time_to_dict


def run_json(capsys, calendar, argv):
    status = main(argv, calendar=calendar)
    captured = capsys.readouterr()
    assert status == 0, captured.err
    return json.loads(captured.out)


def test_time_record_has_all_scales_and_numeric_precision(calendar):
    record = time_to_dict(calendar.new_moon(0), ts=calendar.ts)
    assert record["tt"] == "2000-01-06T18:14:42 TT"
    assert record["utc"] == "2000-01-06T18:13:38 UTC"
    assert record["tai"].endswith(" TAI")
    assert record["publication_resolution_seconds"] == 1
    assert isinstance(record["tt_seconds_since_j2000"], float)
    assert record["tt_jd"] == pytest.approx(2451550.260211783, abs=1e-7)


def test_pre_1600_time_record_uses_minutes_and_preserves_numeric(calendar):
    instant = calendar.new_moon(-5565)
    record = time_to_dict(instant, ts=calendar.ts)
    assert record["tt"] == "1550-01-27T21:25 TT"
    assert record["tai"] == "1550-01-27T21:25 TAI"
    assert record["utc"] is None
    assert record["publication_resolution_seconds"] == 60
    assert record["tt_seconds_since_j2000"] == instant.tt_seconds
    assert record["tt_jd"] == instant.tt_jd


def test_month_json_export_schema_and_consistency(calendar, capsys):
    month = calendar.month(0)
    payload = run_json(capsys, calendar, ["month", "0", "--format", "json"])
    assert payload["schema"] == "syzygiarum.month.v1"
    exported = payload["month"]
    assert exported["label"] == "M0"
    assert exported["number"] == 0
    assert exported["length_seconds"] == month.length_seconds
    assert exported["length_days"] == month.length_days
    assert exported["day_count"] == 30
    assert len(exported["days"]) == 30
    assert len(exported["events"]) == 4
    assert exported["start"]["tt"] == "2000-01-06T18:14:42 TT"
    assert exported["end"]["tt"] == "2000-02-05T13:04:20 TT"
    first = exported["days"][0]
    assert first["label"] == "M0-D1"
    assert first["events"][0]["phase"] == "new_moon"
    assert first["age_start_days"] == 0.0
    last = exported["days"][-1]
    assert last["age_end_days"] == pytest.approx(month.length_days)
    assert last["end"]["tt"] == exported["end"]["tt"]
    # Every day record agrees with the Python API object.
    assert exported == json.loads(json.dumps(month_to_dict(month, ts=calendar.ts)))


def test_month_csv_export_has_one_row_per_day(calendar, capsys):
    status = main(["month", "0", "--format", "csv"], calendar=calendar)
    captured = capsys.readouterr()
    assert status == 0
    rows = list(csv.DictReader(io.StringIO(captured.out)))
    assert len(rows) == 30
    assert rows[0]["label"] == "M0-D1"
    assert rows[0]["event_count"] == "1"
    assert "new_moon 朔" in rows[0]["events"]
    assert rows[1]["event_count"] == "0"
    assert rows[-1]["day"] == "30"
    assert float(rows[-1]["duration_seconds"]) < 86400.0
    assert rows[0]["ephemeris"] == "JPL DE440"
    assert rows[0]["ephemeris_sha256"] == calendar.info.sha256
    assert rows[0]["valid_from_tt"] == calendar.info.coverage_start_tt_text
    assert rows[0]["valid_to_tt"] == calendar.info.coverage_end_tt_text
    assert rows[0]["skyfield_version"] == calendar.info.skyfield_version
    assert rows[0]["publication_precision"].startswith("seconds from 1600-01-01T00:00:00 TT")
    with_full = next(row for row in rows if "full_moon 望" in row["events"])
    assert with_full["label"] == "M0-D15"
    assert "UTC" in with_full["events"] and "TT" in with_full["events"]


def test_day_json_and_text_exports(calendar, capsys):
    payload = run_json(capsys, calendar, ["day", "0", "15", "--format", "json"])
    assert payload["schema"] == "syzygiarum.day.v1"
    day = payload["day"]
    assert day["label"] == "M0-D15"
    assert day["duration_seconds"] == pytest.approx(86400.0)
    assert len(day["events"]) == 1
    assert day["events"][0]["phase"] == "full_moon"
    assert day["events"][0]["age_days"] == pytest.approx(14.435280147, abs=1e-9)
    assert payload["ephemeris"]["sha256"] == calendar.info.sha256
    assert day == json.loads(json.dumps(day_to_dict(calendar.day(0, 15), ts=calendar.ts)))

    status = main(["day", "0", "15"], calendar=calendar)
    out = capsys.readouterr()
    assert status == 0
    assert out.out.startswith("# 朔望历 | 星历：JPL DE440")
    assert "M0-D15（月龄[14,15)日；望" in out.out
    assert "区间开始：" in out.out and "区间结束：" in out.out
    assert "时长：86400.000 秒" in out.out


def test_convert_cli_with_scale_and_local_time(calendar, capsys):
    payload = run_json(
        capsys,
        calendar,
        ["convert", "2000-01-07 00:00:00", "--scale", "TT", "--format", "json"],
    )
    assert payload["schema"] == "syzygiarum.moment.v1"
    assert payload["moment"]["label"] == "M0-D1"
    assert payload["moment"]["age_days"] == pytest.approx(0.239788217, abs=1e-9)
    assert payload["moment"]["instant"]["tt"] == "2000-01-07T00:00:00 TT"
    assert payload["moment"]["instant"]["utc"] == "2000-01-06T23:58:56 UTC"

    status = main(
        [
            "convert",
            "2000-01-07T02:14:43[Asia/Shanghai]",
            "--tz",
            "Asia/Shanghai",
        ],
        calendar=calendar,
    )
    out = capsys.readouterr()
    assert status == 0
    assert out.out.startswith("# 朔望历 | 星历：JPL DE440")
    assert "时刻：" in out.out and "+08:00 Asia/Shanghai" in out.out
    assert "M0-D1" in out.out


def test_phases_cli_json_and_text(calendar, capsys):
    payload = run_json(
        capsys,
        calendar,
        [
            "phases",
            "2000-01-06T18:14:42 TT",
            "2000-02-05T13:04:20 TT",
            "--format",
            "json",
        ],
    )
    assert payload["schema"] == "syzygiarum.phases.v1"
    assert payload["range"]["include_start"] is True
    assert payload["range"]["include_end"] is False
    assert [e["phase"] for e in payload["events"]] == [
        "new_moon",
        "first_quarter",
        "full_moon",
        "last_quarter",
    ]
    assert payload["events"][0]["age_days"] == 0.0
    assert payload["events"][2]["day"] == 15

    status = main(
        ["phases", "2000-01-01T00:00:00 TT", "2000-01-05T00:00:00 TT"],
        calendar=calendar,
    )
    out = capsys.readouterr()
    assert status == 0
    assert "（该区间没有四相事件）" in out.out
    assert out.out.startswith("# 朔望历 | 星历：JPL DE440")
    status = main(
        ["phases", "2000-01-14T00:00:00 TT", "2000-01-22T00:00:00 TT"],
        calendar=calendar,
    )
    out = capsys.readouterr()
    assert status == 0
    assert "上弦" in out.out and "望" in out.out
    assert "M0-D8" in out.out and "M0-D15" in out.out
    assert "有效区间（TT）" in out.out and "Skyfield" in out.out


def test_info_json_and_text(calendar, capsys):
    payload = run_json(capsys, calendar, ["info", "--format", "json"])
    assert payload["schema"] == "syzygiarum.info.v1"
    assert payload["info"]["label"] == "JPL DE440"
    assert payload["reference_new_moon"]["tt"] == "2000-01-06T18:14:42 TT"
    assert payload["reference_new_moon"]["utc"] == "2000-01-06T18:13:38 UTC"
    assert "1972" in payload["time_scale_policy"]["utc"]
    policy = payload["publication_precision_policy"]
    assert policy["seconds_from_tt"] == "1600-01-01T00:00:00 TT"
    assert "before the boundary" in policy["minutes"]
    status = main(["info"], calendar=calendar)
    out = capsys.readouterr()
    assert status == 0
    assert "月号基准" in out.out and "可用区间（TT）" in out.out and "M0 月首" in out.out
    assert "1600-01-01T00:00:00 TT 起文本显示到秒；更早显示到分钟" in out.out


def test_month_text_starts_with_publication_metadata(calendar, capsys):
    status = main(["month", "0"], calendar=calendar)
    out = capsys.readouterr()
    assert status == 0
    first_line = out.out.splitlines()[0]
    assert first_line.startswith("# 朔望历 | 星历：JPL DE440")
    assert "SHA-256：" + calendar.info.sha256 in first_line
    assert "有效区间（TT）：" + calendar.info.coverage_start_tt_text in first_line
    assert "Skyfield " + calendar.info.skyfield_version in first_line
    assert "\nM0（月长 29.78446423 日" in out.out


def test_pre_1600_month_text_and_csv_follow_minute_policy(calendar, capsys):
    status = main(["month", "-5565"], calendar=calendar)
    out = capsys.readouterr()
    assert status == 0
    assert "发布精度：1600-01-01T00:00:00 TT 起秒级、更早分钟级" in out.out.splitlines()[0]
    assert "M-5565-D1（月龄[0,1)日；朔 0.00000日（1550-01-27T21:25 TT））" in out.out
    assert "1550-01-27T21:25:18 TT" not in out.out

    status = main(["month", "-5565", "--format", "csv"], calendar=calendar)
    out = capsys.readouterr()
    assert status == 0
    rows = list(csv.DictReader(io.StringIO(out.out)))
    assert rows[0]["start_times"] == "1550-01-27T21:25 TT"
    assert "1550-01-27T21:25:18 TT" not in rows[0]["events"]
    assert rows[0]["publication_precision"].endswith("minutes before")


def test_output_file_and_error_exit_code(calendar, capsys, tmp_path):
    destination = tmp_path / "exports" / "month0.json"
    status = main(
        ["month", "0", "--format", "json", "--output", str(destination)],
        calendar=calendar,
    )
    out = capsys.readouterr()
    assert status == 0
    assert str(destination) in out.out
    assert json.loads(destination.read_text(encoding="utf-8"))["month"]["label"] == "M0"

    status = main(["month", "20000"], calendar=calendar)
    out = capsys.readouterr()
    assert status == 2
    assert out.err.startswith("错误：")
    assert "outside" in out.err or "coverage" in out.err


def test_timezone_column_requires_utc_defined(calendar, capsys):
    status = main(
        ["convert", "1900-01-01T00:00:00 TT", "--tz", "Asia/Shanghai"],
        calendar=calendar,
    )
    out = capsys.readouterr()
    assert status == 2
    assert "UTC" in out.err
