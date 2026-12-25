"""Command-line interface for :mod:`syzygiarum`."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ._version import __version__
from .astronomy import download_default_ephemeris
from .calendar import LunarCalendar
from .errors import SyzygiarumError
from .serialize import (
    day_to_csv_row,
    day_to_dict,
    event_to_csv_row,
    event_to_dict,
    moment_to_dict,
    month_to_dict,
    time_to_dict,
)
from .timeutil import SECONDS_PUBLICATION_START_TEXT, format_dual_time, to_instant

PROGRAM = "syzygiarum"


def _location_options() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--ephemeris",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="JPL SPK file to use instead of $SYZYGIARUM_EPHEMERIS or the cache",
    )
    parent.add_argument(
        "--no-download",
        action="store_true",
        default=argparse.SUPPRESS,
        help="never download the default DE440 kernel",
    )
    return parent


def build_parser() -> argparse.ArgumentParser:
    location = _location_options()
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description=(
            "朔望历：以真实朔定月首、以连续月龄日定日期的纯月相历。"
            "发布精度：1600-01-01T00:00:00 TT 起秒级，更早分钟级。"
        ),
        parents=[location],
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("info", parents=[location], help="show ephemeris, epoch and time-scale policy")
    p.add_argument("--format", choices=("text", "json"), default="text")
    p.add_argument("--output", metavar="PATH")
    p.set_defaults(handler=_cmd_info)

    p = sub.add_parser("download", help="download and SHA-256 verify the official JPL DE440 kernel")
    p.add_argument(
        "--output",
        metavar="PATH",
        help="destination file (default: cache or $SYZYGIARUM_EPHEMERIS)",
    )
    p.add_argument("--url", help="mirror carrying the byte-identical DE440 kernel")
    p.add_argument("--force", action="store_true", help="replace an existing destination after verification")
    p.set_defaults(handler=_cmd_download)

    p = sub.add_parser("month", parents=[location], help="print or export one complete lunar month")
    p.add_argument(
        "month",
        type=int,
        metavar="MONTH",
        help="continuous month number (M0 is the reference month)",
    )
    p.add_argument("--format", choices=("text", "json", "csv"), default="text")
    p.add_argument("--tz", metavar="IANA", help="add an IANA local-time column (1972+)")
    p.add_argument("--age-decimals", type=int, default=5)
    p.add_argument("--output", metavar="PATH")
    p.set_defaults(handler=_cmd_month)

    p = sub.add_parser("day", parents=[location], help="convert M<month>-D<day> to its time interval")
    p.add_argument("month", type=int, metavar="MONTH")
    p.add_argument("day", type=int, metavar="DAY")
    p.add_argument("--format", choices=("text", "json"), default="text")
    p.add_argument("--tz", metavar="IANA", help="add an IANA local-time field (1972+)")
    p.add_argument("--age-decimals", type=int, default=5)
    p.add_argument("--output", metavar="PATH")
    p.set_defaults(handler=_cmd_day)

    p = sub.add_parser("convert", parents=[location], help="convert a timestamp to its lunar date and age")
    p.add_argument("timestamp", metavar="TIMESTAMP")
    p.add_argument("--scale", choices=("TT", "TAI", "UTC"), help="scale for an unlabelled timestamp")
    p.add_argument("--tz", metavar="IANA", help="add an IANA local-time field (1972+)")
    p.add_argument("--format", choices=("text", "json"), default="text")
    p.add_argument("--age-decimals", type=int, default=5)
    p.add_argument("--output", metavar="PATH")
    p.set_defaults(handler=_cmd_convert)

    p = sub.add_parser("phases", parents=[location], help="list real phase events in [START, END)")
    p.add_argument("start", metavar="START")
    p.add_argument("end", metavar="END")
    p.add_argument("--scale", choices=("TT", "TAI", "UTC"), help="scale for unlabelled endpoints")
    p.add_argument("--tz", metavar="IANA", help="add IANA local-time fields (1972+)")
    p.add_argument("--format", choices=("text", "json", "csv"), default="text")
    p.add_argument("--age-decimals", type=int, default=5)
    p.add_argument("--output", metavar="PATH")
    p.set_defaults(handler=_cmd_phases)
    return parser


def _info_record(calendar: LunarCalendar) -> dict[str, Any]:
    return {
        "schema": "syzygiarum.info.v1",
        "info": calendar.info.to_dict(),
        "reference_epoch_tt": calendar.reference_text,
        "month_zero_rule": "first real new moon at or after 2000-01-01T00:00:00 TT",
        "reference_new_moon": time_to_dict(calendar.reference_new_moon, ts=calendar.ts),
        "time_scale_policy": {
            "tt": "canonical, all supported instants",
            "tai": "TT - 32.184 seconds (proleptic outside its historical adoption)",
            "utc": "1972-01-01T00:00:00 UTC onward; future leap seconds follow Skyfield's bundled table",
            "local": "IANA zones, 1972 and later only",
        },
        "publication_precision_policy": {
            "seconds_from_tt": SECONDS_PUBLICATION_START_TEXT,
            "seconds": "from the boundary onward",
            "minutes": "before the boundary",
            "note": "text times are rounded; date boundaries and JSON numeric fields stay unrounded",
            "accuracy_evidence": "docs/accuracy.md",
        },
    }


def _emit_text(text: str, output: str | None) -> None:
    rendered = text.rstrip("\n") + "\n"
    if output:
        destination = Path(output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"已写入：{destination}")
    else:
        sys.stdout.write(rendered)


def _emit_json(payload: Any, output: str | None) -> None:
    _emit_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False), output)


def _emit_csv(rows: list[dict[str, Any]], fieldnames: list[str], output: str | None) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    _emit_text(buffer.getvalue(), output)


def _validate_age_decimals(value: int) -> int:
    if not 0 <= value <= 12:
        raise SyzygiarumError("--age-decimals must be between 0 and 12")
    return value


def _publication_banner(calendar: LunarCalendar) -> str:
    info = calendar.info
    return (
        f"# 朔望历 | 星历：{info.label}（{info.filename}） | SHA-256：{info.sha256} | "
        f"有效区间（TT）：{info.coverage_start_tt_text} 至 {info.coverage_end_tt_text} | "
        f"Skyfield {info.skyfield_version} / jplephem {info.jplephem_version} | "
        f"发布精度：{SECONDS_PUBLICATION_START_TEXT} 起秒级、更早分钟级"
        "（时间四舍五入；日期边界使用未舍入值）"
    )


def _csv_provenance_fields(calendar: LunarCalendar) -> dict[str, str]:
    info = calendar.info
    return {
        "ephemeris": info.label,
        "ephemeris_sha256": info.sha256,
        "valid_from_tt": info.coverage_start_tt_text,
        "valid_to_tt": info.coverage_end_tt_text,
        "skyfield_version": info.skyfield_version,
        "publication_precision": (f"seconds from {SECONDS_PUBLICATION_START_TEXT}; minutes before"),
    }


def _cmd_download(args: argparse.Namespace) -> int:
    target = download_default_ephemeris(args.output, url=args.url, force=args.force)
    sys.stdout.write(f"已下载并校验：{target}\n")
    return 0


def _cmd_info(args: argparse.Namespace, calendar: LunarCalendar) -> int:
    record = _info_record(calendar)
    if args.format == "json":
        _emit_json(record, args.output)
        return 0
    info = calendar.info
    lines = [
        f"朔望历 {PROGRAM} {__version__}",
        f"星历：{info.label}（{info.filename}）",
        f"文件：{info.path}",
        f"SHA-256：{info.sha256}（{info.file_size} 字节）",
        f"可用区间（TT）：{info.coverage_start_tt_text} 至 {info.coverage_end_tt_text}",
        f"内核原始范围（TDB JD）：{info.kernel_start_tdb_jd:.1f} 至 {info.kernel_end_tdb_jd:.1f}",
        f"月号基准：{calendar.reference_text} 起（含）首个真实朔为 M0",
        f"M0 月首：{format_dual_time(calendar.reference_new_moon, ts=calendar.ts)}",
        "月内日期：第 n 日＝月龄 [n-1, n) 日；最后一日在下一朔立即结束；不使用午夜、年或闰月。",
        "时标：全区间 TT；TAI=TT−32.184 秒；UTC 自 1972-01-01 起提供。",
        "发布精度：1600-01-01T00:00:00 TT 起文本显示到秒；更早显示到分钟。",
        "模型误差证据与发布精度依据见 docs/accuracy.md。",
        f"Skyfield {info.skyfield_version}；jplephem {info.jplephem_version}",
    ]
    _emit_text("\n".join(lines), args.output)
    return 0


def _cmd_month(args: argparse.Namespace, calendar: LunarCalendar) -> int:
    age_decimals = _validate_age_decimals(args.age_decimals)
    month = calendar.month(args.month)
    if args.format == "json":
        payload = {
            "schema": "syzygiarum.month.v1",
            "ephemeris": calendar.info.to_dict(),
            "month": month_to_dict(month, timezone=args.tz, ts=calendar.ts),
        }
        _emit_json(payload, args.output)
    elif args.format == "csv":
        rows = [
            {
                **day_to_csv_row(day, timezone=args.tz, ts=calendar.ts),
                **_csv_provenance_fields(calendar),
            }
            for day in month.days()
        ]
        fieldnames = [
            "month_number",
            "day",
            "label",
            "age_start_days",
            "age_end_days",
            "duration_seconds",
            "start_times",
            "end_times",
            "event_count",
            "events",
            "ephemeris",
            "ephemeris_sha256",
            "valid_from_tt",
            "valid_to_tt",
            "skyfield_version",
            "publication_precision",
        ]
        _emit_csv(rows, fieldnames, args.output)
    else:
        text = (
            _publication_banner(calendar) + "\n" + month.format(age_decimals=age_decimals, timezone=args.tz)
        )
        _emit_text(text, args.output)
    return 0


def _cmd_day(args: argparse.Namespace, calendar: LunarCalendar) -> int:
    age_decimals = _validate_age_decimals(args.age_decimals)
    day = calendar.day(args.month, args.day)
    if args.format == "json":
        payload = {
            "schema": "syzygiarum.day.v1",
            "ephemeris": calendar.info.to_dict(),
            "day": day_to_dict(day, timezone=args.tz, ts=calendar.ts),
        }
        _emit_json(payload, args.output)
        return 0
    lines = [
        _publication_banner(calendar),
        day.format(age_decimals=age_decimals, timezone=args.tz),
        f"区间开始：{format_dual_time(day.start, timezone=args.tz, ts=calendar.ts)}",
        f"区间结束：{format_dual_time(day.end, timezone=args.tz, ts=calendar.ts)}",
        f"时长：{day.duration_seconds:.3f} 秒（{day.duration_days:.8f} 日）",
    ]
    _emit_text("\n".join(lines), args.output)
    return 0


def _cmd_convert(args: argparse.Namespace, calendar: LunarCalendar) -> int:
    age_decimals = _validate_age_decimals(args.age_decimals)
    instant = to_instant(args.timestamp, scale=args.scale, ts=calendar.ts)
    moment = calendar.at(instant)
    if args.format == "json":
        payload = {
            "schema": "syzygiarum.moment.v1",
            "ephemeris": calendar.info.to_dict(),
            "moment": moment_to_dict(moment, timezone=args.tz, ts=calendar.ts),
        }
        _emit_json(payload, args.output)
        return 0
    lines = [
        _publication_banner(calendar),
        f"时刻：{format_dual_time(moment.instant, timezone=args.tz, ts=calendar.ts)}",
        f"日期：{moment.lunar_day.format(age_decimals=age_decimals, timezone=args.tz)}",
        f"精确月龄：{moment.age_days:.10f} 日",
    ]
    _emit_text("\n".join(lines), args.output)
    return 0


def _cmd_phases(args: argparse.Namespace, calendar: LunarCalendar) -> int:
    age_decimals = _validate_age_decimals(args.age_decimals)
    start = to_instant(args.start, scale=args.scale, ts=calendar.ts)
    end = to_instant(args.end, scale=args.scale, ts=calendar.ts)
    events = calendar.phases_between(start, end, include_start=True, include_end=False)
    if args.format == "json":
        payload = {
            "schema": "syzygiarum.phases.v1",
            "ephemeris": calendar.info.to_dict(),
            "range": {
                "start": time_to_dict(start, timezone=args.tz, ts=calendar.ts),
                "end": time_to_dict(end, timezone=args.tz, ts=calendar.ts),
                "include_start": True,
                "include_end": False,
            },
            "events": [event_to_dict(event, timezone=args.tz, ts=calendar.ts) for event in events],
        }
        _emit_json(payload, args.output)
    elif args.format == "csv":
        rows = [
            {
                **event_to_csv_row(event, timezone=args.tz, ts=calendar.ts),
                **_csv_provenance_fields(calendar),
            }
            for event in events
        ]
        fieldnames = [
            "month_number",
            "day",
            "phase",
            "name_zh",
            "angle_degrees",
            "age_days",
            "times",
            "ephemeris",
            "ephemeris_sha256",
            "valid_from_tt",
            "valid_to_tt",
            "skyfield_version",
            "publication_precision",
        ]
        _emit_csv(rows, fieldnames, args.output)
    else:
        lines = [_publication_banner(calendar)] + [
            f"M{event.month_number}-D{event.day}  "
            + event.format(
                age_decimals=age_decimals,
                timezone=args.tz,
                include_time=True,
            )
            for event in events
        ]
        if len(lines) == 1:
            lines.append("（该区间没有四相事件）")
        _emit_text("\n".join(lines), args.output)
    return 0


def main(argv: Sequence[str] | None = None, *, calendar: LunarCalendar | None = None) -> int:
    """CLI entry point; returns a process exit status instead of raising."""

    if argv is None and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "command") or args.command is None:
        parser.print_help()
        return 0
    try:
        if args.command == "download":
            return _cmd_download(args)
        active_calendar = calendar or LunarCalendar(
            getattr(args, "ephemeris", None),
            download=not getattr(args, "no_download", False),
        )
        return args.handler(args, active_calendar)
    except (SyzygiarumError, OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
