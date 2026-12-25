"""Cross-check DE440 phase times against an independently loaded DE441 kernel.

This is an optional, slow validation.  It does not replace the DE440
calculation; it measures how much the phase instants change when the JPL
ephemeris fit changes.  Use a DE441 file whose coverage includes 1550--2650
(part 1 usually suffices).
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import UTC, datetime
from pathlib import Path

from syzygiarum import (
    EphemerisEngine,
    EphemerisRangeError,
    Instant,
    LunarCalendar,
    format_instant,
)
from syzygiarum.timeutil import TimeScale

ROOT = Path(__file__).resolve().parents[1]


def _portable_info(info) -> dict:
    record = info.to_dict()
    record["path"] = record["filename"]
    return record


def _event_pairs(start: Instant, end: Instant, de440: EphemerisEngine, de441: EphemerisEngine):
    left = de440.phases_between(start, end, include_start=True, include_end=False)
    right = de441.phases_between(start, end, include_start=True, include_end=False)
    if [event.phase for event in left] != [event.phase for event in right]:
        raise AssertionError(
            f"phase sequences differ for window {format_instant(start, scale='TT')} .. "
            f"{format_instant(end, scale='TT')}"
        )
    return left, right


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--de440", type=Path, default=ROOT / ".cache" / "de440.bsp")
    parser.add_argument(
        "--de441",
        type=Path,
        nargs="+",
        required=True,
        help="one or more DE441 SPK parts whose combined coverage includes 1550--2650",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "validation" / "de441_crosscheck.json",
    )
    args = parser.parse_args()

    cal = LunarCalendar(args.de440, download=False)
    de440 = cal.engine
    de441_engines = [
        EphemerisEngine(
            path,
            download=False,
            label=f"JPL DE441 (cross-check kernel, {Path(path).name})",
        )
        for path in args.de441
    ]
    start_floor = de440.info.coverage_start_tt
    end_ceiling = de440.info.coverage_end_tt

    # One 365.25-day window every 20 years (plus the final complete year near
    # the upper edge) samples every century of the DE440 interval.
    # Include 1595 and 1600 explicitly around the publication-policy boundary
    # (seconds from 1600 TT) in addition to the twenty-year grid.
    epoch_years = sorted(set([*range(1550, 2650, 20), 1595, 1600, 2649]))
    all_epochs = []
    all_differences: list[float] = []
    for year in epoch_years:
        start = Instant.from_tt_jd(cal.ts.tt(year, 1, 1).tt)
        if start < start_floor:
            start = start_floor
        end = Instant(start.tt_seconds + 365.25 * 86400.0)
        if end > end_ceiling.add_seconds(-1.0):
            end = Instant(end_ceiling.tt_seconds - 1.0)
        if end <= start:
            continue
        covering = [
            engine
            for engine in de441_engines
            if engine.info.coverage_start_tt <= start and engine.info.coverage_end_tt >= end
        ]
        if not covering:
            raise EphemerisRangeError(f"no supplied DE441 part covers the comparison window beginning {year}")
        de441 = covering[0]
        left, right = _event_pairs(start, end, de440, de441)
        differences = [
            right_event.instant.tt_seconds - left_event.instant.tt_seconds
            for left_event, right_event in zip(left, right, strict=True)
        ]
        if not differences:
            continue
        all_differences.extend(differences)
        worst_index = max(range(len(differences)), key=lambda index: abs(differences[index]))
        all_epochs.append(
            {
                "year": year,
                "events_compared": len(differences),
                "mean_signed_seconds": sum(differences) / len(differences),
                "min_signed_seconds": min(differences),
                "max_signed_seconds": max(differences),
                "max_abs_seconds": abs(differences[worst_index]),
                "worst_event_phase": left[worst_index].phase.machine_name,
                "worst_event_tt": format_instant(
                    left[worst_index].instant, scale=TimeScale.TT, resolution="second"
                ),
            }
        )
        print(f"{year}: {len(differences)} events, max |DE441-DE440| = {abs(differences[worst_index]):.4f} s")

    worst_epoch = max(all_epochs, key=lambda row: row["max_abs_seconds"])
    rms = math.sqrt(sum(value * value for value in all_differences) / len(all_differences))
    result = {
        "schema": "syzygiarum.validation.de441_crosscheck.v1",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "purpose": (
            "Empirical sensitivity/disagreement between the DE440 and DE441 ephemeris "
            "fits, not a formal statement of DE440's absolute error."
        ),
        "de440": _portable_info(de440.info),
        "de441": [_portable_info(engine.info) for engine in de441_engines],
        "sampling": {
            "epoch_years": epoch_years,
            "window_days": 365.25,
            "windows_compared": len(all_epochs),
            "events_compared": len(all_differences),
        },
        "difference_de441_minus_de440_seconds": {
            "rms": rms,
            "max_abs": max(abs(value) for value in all_differences),
            "min_signed": min(all_differences),
            "max_signed": max(all_differences),
            "worst_epoch": worst_epoch,
        },
        "by_epoch": all_epochs,
        "checks": {
            "same_number_and_order_of_phases_in_every_window": True,
            "max_abs_under_half_a_second": max(abs(value) for value in all_differences) < 0.5,
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Compared {len(all_differences)} events in {len(all_epochs)} windows; "
        f"max |difference| = {result['difference_de441_minus_de440_seconds']['max_abs']:.4f} s"
    )
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
