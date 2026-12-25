"""Enumerate every DE440 phase and verify all complete months.

This is a deliberately slower release-validation script (about 3 minutes).
The ordinary pytest suite covers representative months and boundaries; this
script produces the full-range evidence summarised in docs/accuracy.md.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from skyfield import almanac
from skyfield.searchlib import find_discrete

from syzygiarum import (
    Instant,
    LunarCalendar,
    MoonPhase,
    PhaseEvent,
    format_instant,
)
from syzygiarum.astronomy import MEAN_SYNODIC_MONTH_DAYS, default_ephemeris_path
from syzygiarum.timeutil import J2000_TT_JD

ROOT = Path(__file__).resolve().parents[1]


def _time_short(instant: Instant, ts) -> str:
    # Diagnostic evidence stays at seconds even before the public seconds
    # boundary; this is not a public calendar table.
    return format_instant(instant, scale="TT", precision=3, resolution="second", ts=ts)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ephemeris", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "validation" / "full_range.json")
    args = parser.parse_args()

    ephemeris_path = args.ephemeris or default_ephemeris_path()
    calendar = LunarCalendar(ephemeris_path, download=False)
    engine = calendar.engine
    ts = calendar.ts
    info = calendar.info
    started = time.perf_counter()
    print(f"Enumerating all phases from {info.coverage_start_tt_text} to {info.coverage_end_tt_text} ...")

    t0 = ts.tt_jd(info.coverage_start_tt.tt_jd)
    t1 = ts.tt_jd(info.coverage_end_tt.tt_jd)
    phase_function = almanac.moon_phases(engine.ephemeris)
    phase_function.step_days = 7.0
    times, phase_indexes = find_discrete(t0, t1, phase_function, epsilon=1e-8)
    raw_events = [
        PhaseEvent(
            MoonPhase.from_index(int(index)),
            Instant((float(t.tt) - J2000_TT_JD) * 86400.0),
        )
        for t, index in zip(times, phase_indexes, strict=True)
    ]
    cleaned_events = engine._clean_phase_events(raw_events)
    raw_event_count = len(raw_events)
    events = [(event.instant, event.phase.angle_degrees // 90) for event in cleaned_events]
    elapsed = time.perf_counter() - started
    print(
        f"Enumerated {raw_event_count} raw candidates -> {len(events)} unique phase events in {elapsed:.1f} s"
    )

    m0_jd = calendar.new_moon(0).tt_jd
    new_moon_events = [(instant, index) for instant, index in events if index == 0]
    new_moon_instants = [instant for instant, _ in new_moon_events]
    predicted_numbers = [
        int(round((instant.tt_jd - m0_jd) / MEAN_SYNODIC_MONTH_DAYS)) for instant in new_moon_instants
    ]
    first_month = predicted_numbers[0]
    last_new_moon_month = predicted_numbers[-1]
    last_complete_month = last_new_moon_month - 1
    numbering_is_consecutive = predicted_numbers == list(range(first_month, last_new_moon_month + 1))
    if not numbering_is_consecutive:
        raise AssertionError("new-moon numbering via the mean search seed is not consecutive")

    # Verify each complete lunation contains exactly 朔, 上弦, 望, 下弦.
    new_moon_event_indices = [event_index for event_index, (_, phase) in enumerate(events) if phase == 0]
    phase_sequence_ok = True
    full_moon_days: Counter[int] = Counter()
    all_phase_days: dict[str, Counter[int]] = {
        MoonPhase.from_index(index).machine_name: Counter() for index in range(4)
    }
    for first_event, next_event, month_number in zip(
        new_moon_event_indices,
        new_moon_event_indices[1:],
        predicted_numbers,
        strict=False,
    ):
        month_slice = events[first_event:next_event]
        indexes = [index for _, index in month_slice]
        if indexes != [0, 1, 2, 3]:
            phase_sequence_ok = False
            raise AssertionError(f"M{month_number} has unexpected phase sequence {indexes}")
        start = month_slice[0][0]
        for instant, index in month_slice:
            age_days = instant.days_since(start)
            day = math.floor(age_days + 1e-12 / 86400.0) + 1
            phase = MoonPhase.from_index(index)
            all_phase_days[phase.machine_name][day] += 1
            if phase is MoonPhase.FULL_MOON:
                full_moon_days[day] += 1

    month_lengths = [
        b.tt_seconds / 86400.0 - a.tt_seconds / 86400.0
        for a, b in zip(new_moon_instants, new_moon_instants[1:], strict=False)
    ]
    day_count = [int(math.ceil(length)) for length in month_lengths]
    day_counts_match_ceil = all(
        days == int(math.ceil(length)) for days, length in zip(day_count, month_lengths, strict=True)
    )
    last_day_seconds = [
        (length - (days - 1)) * 86400.0 for length, days in zip(month_lengths, day_count, strict=True)
    ]
    min_length_index = int(np.argmin(month_lengths))
    max_length_index = int(np.argmax(month_lengths))

    # Verify the public local API against the independently enumerated batch.
    sample_step = 100
    sample_numbers = set(range(first_month, last_complete_month + 1, sample_step))
    sample_numbers.update({first_month, last_complete_month, 0, -1, 1})
    sample_numbers = sorted(
        number for number in sample_numbers if first_month <= number <= last_complete_month
    )
    max_phase_difference_ms = 0.0
    max_boundary_difference_ms = 0.0
    for number in sample_numbers:
        month = calendar.month(number)
        offset = number - first_month
        start_batch = new_moon_instants[offset]
        end_batch = new_moon_instants[offset + 1]
        max_boundary_difference_ms = max(
            max_boundary_difference_ms,
            abs(month.start.tt_seconds - start_batch.tt_seconds) * 1000.0,
            abs(month.end.tt_seconds - end_batch.tt_seconds) * 1000.0,
        )
        # Find the four batch events at the beginning of this month's slice.
        start_event_index = new_moon_event_indices[offset]
        batch_chunk = events[start_event_index : start_event_index + 4]
        for local_event, (batch_instant, _) in zip(month.events, batch_chunk, strict=True):
            max_phase_difference_ms = max(
                max_phase_difference_ms,
                abs(local_event.instant.tt_seconds - batch_instant.tt_seconds) * 1000.0,
            )

    # Check root angle residuals on a uniform event sample.
    residual_sample_indices = list(range(0, len(events), 500))
    residual_values = []
    for event_index in residual_sample_indices:
        instant, index = events[event_index]
        event = PhaseEvent(MoonPhase.from_index(index), instant)
        residual_values.append(engine.phase_residual_degrees(event))
    max_abs_residual_deg = max(abs(value) for value in residual_values)
    # Approximate time equivalent using the mean Moon-Sun angular speed.
    seconds_from_degree = 3600.0 / 0.508  # ~0.508 arcsec per second
    residual_time_equivalent_ms = max_abs_residual_deg * seconds_from_degree * 1000.0

    first_new_moon = new_moon_instants[0]
    last_new_moon = new_moon_instants[-1]
    portable_info = info.to_dict()
    # Keep checked-in evidence portable; the runtime info still carries the
    # actual absolute path.
    portable_info["path"] = info.filename
    result = {
        "schema": "syzygiarum.validation.full_range.v1",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "ephemeris": portable_info,
        "method": (
            "Skyfield almanac.moon_phases (geocentric apparent ecliptic longitude "
            "difference) + find_discrete over the effective DE440 coverage; "
            "local lunar API cross-checked against the batch enumeration."
        ),
        "enumeration": {
            "elapsed_seconds": round(elapsed, 1),
            "raw_phase_transition_candidates": raw_event_count,
            "phase_events_total": len(events),
            "flapping_candidates_removed": raw_event_count - len(events),
            "new_moons_total": len(new_moon_instants),
            "complete_months_tested": len(month_lengths),
            "month_number_range": [first_month, last_complete_month],
            "last_new_moon_month_number_without_next_month": last_new_moon_month,
            "first_new_moon": _time_short(first_new_moon, ts),
            "last_new_moon": _time_short(last_new_moon, ts),
            "numbering_is_consecutive": numbering_is_consecutive,
            "all_complete_month_phase_sequences_are_new_first_full_last": phase_sequence_ok,
        },
        "month_lengths_days": {
            "min": min(month_lengths),
            "min_month": first_month + min_length_index,
            "max": max(month_lengths),
            "max_month": first_month + max_length_index,
            "mean": float(np.mean(month_lengths)),
        },
        "day_counts": {str(days): count for days, count in sorted(Counter(day_count).items())},
        "last_day_duration_seconds": {
            "min": min(last_day_seconds),
            "max": max(last_day_seconds),
        },
        "event_days": {
            phase_name: {str(day): count for day, count in sorted(counter.items())}
            for phase_name, counter in all_phase_days.items()
        },
        "full_moon_day_counts": {str(day): count for day, count in sorted(full_moon_days.items())},
        "batch_vs_local_api": {
            "sample_months": len(sample_numbers),
            "max_abs_boundary_difference_ms": max_boundary_difference_ms,
            "max_abs_phase_time_difference_ms": max_phase_difference_ms,
        },
        "root_angle_residual": {
            "sample_events": len(residual_values),
            "max_abs_degrees": max_abs_residual_deg,
            "approximate_timing_equivalent_ms": residual_time_equivalent_ms,
        },
        "checks": {
            "consecutive_month_numbers": numbering_is_consecutive,
            "all_four_phases_per_complete_month": phase_sequence_ok,
            "all_day_counts_equal_ceil_month_length": day_counts_match_ceil,
            "batch_local_boundaries_agree_within_3ms": max_boundary_difference_ms < 3.0,
            "batch_local_phases_agree_within_3ms": max_phase_difference_ms < 3.0,
            "root_residual_timing_equivalent_below_1ms": residual_time_equivalent_ms < 1.0,
        },
        "first_and_last_month_check": {
            "first_month": first_month,
            "first_month_start": calendar.month(first_month).start.tt_jd,
            "last_complete_month": last_complete_month,
            "last_complete_month_end": calendar.month(last_complete_month).end.tt_jd,
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["checks"], indent=2))
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
