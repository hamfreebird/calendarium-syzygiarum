"""Real-syzygy astronomy backed by Skyfield and a JPL SPK kernel."""

from __future__ import annotations

import hashlib
import importlib.metadata
import math
import os
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from skyfield import almanac
from skyfield.api import Loader
from skyfield.errors import EphemerisRangeError as SkyfieldEphemerisRangeError
from skyfield.framelib import ecliptic_frame
from skyfield.searchlib import find_discrete
from skyfield.timelib import Time, Timescale

from ._version import __version__
from .errors import (
    EphemerisDownloadError,
    EphemerisFormatError,
    EphemerisNotConfiguredError,
    EphemerisRangeError,
)
from .model import Instant, MoonPhase, PhaseEvent
from .timeutil import J2000_TT_JD, format_instant

DEFAULT_EPHEMERIS_FILENAME = "de440.bsp"
#: Canonical source, an official NAIF mirror, and a hash-verified public mirror
#: (the last was used during development when JPL was unreachable).  Every
#: candidate must produce byte-for-byte the same DE440 kernel.
DEFAULT_EPHEMERIS_URLS = (
    "https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de440.bsp",
    "https://naif.jpl.nasa.gov/pub/naif/generic_kernels/spk/planets/de440.bsp",
    "https://huggingface.co/datasets/phanerozoic/JPL-DE440-DE441/resolve/main/spk/de440.bsp",
)
DEFAULT_EPHEMERIS_URL = DEFAULT_EPHEMERIS_URLS[0]
DEFAULT_EPHEMERIS_SHA256 = "a4ce9bf9b3282becc9f4b2ac3cebe03a2ae7599981aabd7265fd8482fff7c4b5"
DEFAULT_EPHEMERIS_SIZE = 119_799_808
DEFAULT_EPHEMERIS_TIMEOUT_SECONDS = 30
EPHEMERIS_ENV_VAR = "SYZYGIARUM_EPHEMERIS"
EPHEMERIS_URL_ENV_VAR = "SYZYGIARUM_EPHEMERIS_URL"

#: Internal six-hour margin at each SPK edge.  Skyfield's apparent positions
#: look backward by light-travel time, so evaluating exactly at a segment's
#: endpoints can step outside the kernel.  This margin does not discard any
#: complete month near the beginning/end of DE440's full 1550--2650 span.
DEFAULT_COVERAGE_MARGIN_DAYS = 0.25

#: Month 0 is the first true new moon at or after this TT instant.
REFERENCE_EPOCH_TT_SECONDS = -43200.0  # 2000-01-01T00:00:00 TT

#: Meeus, *Astronomical Algorithms* (2nd ed.), mean lunar-phase polynomial.
#: These are search seeds only.  Returned event times always come from the
#: real, apparent-longitude root in DE440; a mean phase is never published.
MEAN_NEW_MOON_EPOCH_JD = 2451550.09766
MEAN_SYNODIC_MONTH_DAYS = 29.530588861

_RELEVANT_TARGETS = frozenset({3, 10, 301, 399})  # EMB, Sun, Moon, Earth
# At a quadrant boundary the integer phase-index function can briefly flap
# between adjacent values because of floating-point rounding.  Skyfield's
# find_discrete may then report several candidate transition times within a
# few dozen microseconds of one real root.  Real phase events are days apart,
# so grouping candidates within one second is unambiguous.
_DUPLICATE_PHASE_TOLERANCE_SECONDS = 1.0
_MAX_ROOT_ANGLE_RESIDUAL_DEGREES = 0.01


def mean_new_moon_jd(mean_index: int) -> float:
    """Approximate JDE of new moon for the internal Meeus mean-phase index."""

    k = float(mean_index)
    t = k / 1236.85
    return (
        MEAN_NEW_MOON_EPOCH_JD
        + MEAN_SYNODIC_MONTH_DAYS * k
        + 0.00015437 * t**2
        - 0.000000150 * t**3
        + 0.00000000073 * t**4
    )


def default_cache_dir() -> Path:
    """Platform-appropriate cache directory for the default DE440 kernel."""

    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "syzygiarum" / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "syzygiarum"
    xdg = os.environ.get("XDG_CACHE_HOME")
    return (Path(xdg) if xdg else Path.home() / ".cache") / "syzygiarum"


def default_ephemeris_path() -> Path:
    """Path selected by ``SYZYGIARUM_EPHEMERIS`` or the platform cache."""

    override = os.environ.get(EPHEMERIS_ENV_VAR)
    if override:
        return Path(override).expanduser()
    return default_cache_dir() / DEFAULT_EPHEMERIS_FILENAME


def sha256_file(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _is_expected_de440(path: Path) -> bool:
    return path.stat().st_size == DEFAULT_EPHEMERIS_SIZE and (sha256_file(path) == DEFAULT_EPHEMERIS_SHA256)


def _stream_verified_de440(
    source: str,
    temporary: Path,
    progress: Callable[[int, int | None], None] | None,
) -> None:
    request = urllib.request.Request(source, headers={"User-Agent": f"calendarium-syzygiarum/{__version__}"})
    with urllib.request.urlopen(request, timeout=DEFAULT_EPHEMERIS_TIMEOUT_SECONDS) as response:
        total_header = response.headers.get("Content-Length")
        total = int(total_header) if total_header and total_header.isdigit() else None
        received = 0
        with temporary.open("wb") as out:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                out.write(block)
                received += len(block)
                if progress is not None:
                    progress(received, total)
    size = temporary.stat().st_size
    digest = sha256_file(temporary)
    if size != DEFAULT_EPHEMERIS_SIZE or digest != DEFAULT_EPHEMERIS_SHA256:
        raise EphemerisFormatError(
            "downloaded ephemeris failed its DE440 integrity check "
            f"(size={size}, sha256={digest}); no file was installed"
        )


def download_default_ephemeris(
    destination: str | os.PathLike[str] | None = None,
    *,
    url: str | None = None,
    force: bool = False,
    progress: Callable[[int, int | None], None] | None = None,
) -> Path:
    """Download, checksum and atomically install the official DE440 kernel.

    With no explicit source, try the default JPL SSD URL, the official NAIF
    mirror and then a hash-verified public mirror.  Setting
    ``SYZYGIARUM_EPHEMERIS_URL`` or passing ``url=`` restricts the attempt to
    that single source.  The fixed size and SHA-256 are always enforced before
    an atomic install.  A missing or wrong existing file is never silently
    overwritten unless ``force=True``.
    """

    target = Path(destination).expanduser() if destination is not None else default_ephemeris_path()
    if target.exists() and not force:
        if _is_expected_de440(target):
            return target
        raise EphemerisFormatError(
            f"{target} exists but is not the expected JPL DE440 kernel; move it aside or pass force=True"
        )

    explicit_source = url or os.environ.get(EPHEMERIS_URL_ENV_VAR)
    sources = (explicit_source,) if explicit_source else DEFAULT_EPHEMERIS_URLS
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".part")
    failures: list[tuple[str, str]] = []
    try:
        for source in sources:
            try:
                _stream_verified_de440(source, temporary, progress)
                os.replace(temporary, target)
                return target
            except (OSError, EphemerisFormatError) as exc:
                failures.append((source, str(exc)))
                temporary.unlink(missing_ok=True)
        detail = "\n".join(f"  - {source}: {message}" for source, message in failures)
        raise EphemerisDownloadError(
            "could not download and verify the JPL DE440 ephemeris from any source:\n"
            f"{detail}\n"
            "Set SYZYGIARUM_EPHEMERIS to an existing de440.bsp, or set "
            "SYZYGIARUM_EPHEMERIS_URL to a byte-identical mirror."
        )
    finally:
        temporary.unlink(missing_ok=True)


def ensure_ephemeris(
    path: str | os.PathLike[str] | None = None,
    *,
    download: bool = True,
) -> Path:
    """Resolve an existing kernel, downloading the default DE440 if allowed."""

    if path is not None:
        resolved = Path(path).expanduser()
        if not resolved.is_file():
            raise EphemerisNotConfiguredError(f"ephemeris file not found: {resolved}")
        return resolved.resolve()

    resolved = default_ephemeris_path()
    if resolved.is_file():
        return resolved.resolve()
    if not download:
        raise EphemerisNotConfiguredError(
            f"ephemeris file not found: {resolved}. Run `syzygiarum download` or pass an SPK path explicitly."
        )
    return download_default_ephemeris(resolved).resolve()


@dataclass(frozen=True, slots=True)
class EphemerisInfo:
    """Provenance and effective coverage of the loaded JPL SPK kernel."""

    label: str
    filename: str
    path: str
    sha256: str
    file_size: int
    kernel_start_tdb_jd: float
    kernel_end_tdb_jd: float
    coverage_start_tt: Instant
    coverage_end_tt: Instant
    coverage_start_tt_text: str
    coverage_end_tt_text: str
    skyfield_version: str
    jplephem_version: str
    source_url: str | None
    coverage_margin_days: float = DEFAULT_COVERAGE_MARGIN_DAYS

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "filename": self.filename,
            "path": self.path,
            "sha256": self.sha256,
            "file_size": self.file_size,
            "kernel_start_tdb_jd": self.kernel_start_tdb_jd,
            "kernel_end_tdb_jd": self.kernel_end_tdb_jd,
            "coverage_start_tt": self.coverage_start_tt_text,
            "coverage_end_tt": self.coverage_end_tt_text,
            "coverage_start_tt_seconds": self.coverage_start_tt.tt_seconds,
            "coverage_end_tt_seconds": self.coverage_end_tt.tt_seconds,
            "coverage_margin_days": self.coverage_margin_days,
            "skyfield_version": self.skyfield_version,
            "jplephem_version": self.jplephem_version,
            "source_url": self.source_url,
        }


def _infer_label(filename: str, explicit: str | None) -> str:
    if explicit:
        return explicit
    lowered = filename.lower()
    known = {
        "de440.bsp": "JPL DE440",
        "de440s.bsp": "JPL DE440s",
        "de441_part-1.bsp": "JPL DE441 part 1",
        "de441_part-2.bsp": "JPL DE441 part 2",
    }
    return known.get(lowered, Path(filename).stem)


class EphemerisEngine:
    """Skyfield-backed solver for geocentric apparent-longitude phases."""

    def __init__(
        self,
        ephemeris_path: str | os.PathLike[str] | None = None,
        *,
        download: bool = True,
        label: str | None = None,
        ts: Timescale | None = None,
        source_url: str | None = None,
    ) -> None:
        self.path = ensure_ephemeris(ephemeris_path, download=download)
        self._loader = Loader(str(self.path.parent), verbose=False)
        try:
            self.ephemeris = self._loader(self.path.name)
        except Exception as exc:
            raise EphemerisFormatError(f"cannot open SPK ephemeris {self.path}: {exc}") from exc
        self.ts = ts if ts is not None else self._loader.timescale()

        try:
            self._earth = self.ephemeris["earth"]
            self._moon = self.ephemeris["moon"]
            self._sun = self.ephemeris["sun"]
        except (KeyError, ValueError) as exc:
            raise EphemerisFormatError(
                f"{self.path.name} does not provide Earth, Moon and Sun positions: {exc}"
            ) from exc

        segments = list(self.ephemeris.spk.segments)
        relevant = [segment for segment in segments if int(segment.target) in _RELEVANT_TARGETS]
        if not relevant:
            raise EphemerisFormatError(
                f"{self.path.name} has no Earth/Moon/Sun SPK segments usable by this library"
            )
        self._kernel_start_jd = max(float(segment.start_jd) for segment in relevant)
        self._kernel_end_jd = min(float(segment.end_jd) for segment in relevant)
        self._coverage_start = self._tt_instant(
            self.ts.tdb_jd(self._kernel_start_jd + DEFAULT_COVERAGE_MARGIN_DAYS)
        )
        self._coverage_end = self._tt_instant(
            self.ts.tdb_jd(self._kernel_end_jd - DEFAULT_COVERAGE_MARGIN_DAYS)
        )
        if self._coverage_end <= self._coverage_start:
            raise EphemerisFormatError(f"{self.path.name} has no usable coverage interval")

        self.info = EphemerisInfo(
            label=_infer_label(self.path.name, label),
            filename=self.path.name,
            path=str(self.path),
            sha256=sha256_file(self.path),
            file_size=self.path.stat().st_size,
            kernel_start_tdb_jd=self._kernel_start_jd,
            kernel_end_tdb_jd=self._kernel_end_jd,
            coverage_start_tt=self._coverage_start,
            coverage_end_tt=self._coverage_end,
            # Validity bounds are metadata, not public event timestamps, so
            # keep exact seconds even before the 1600 publication boundary.
            coverage_start_tt_text=format_instant(
                self._coverage_start, scale="TT", resolution="second", ts=self.ts
            ),
            coverage_end_tt_text=format_instant(
                self._coverage_end, scale="TT", resolution="second", ts=self.ts
            ),
            skyfield_version=importlib.metadata.version("skyfield"),
            jplephem_version=importlib.metadata.version("jplephem"),
            source_url=source_url
            or (DEFAULT_EPHEMERIS_URL if self.path.name.lower() == "de440.bsp" else None),
        )
        self._phase_index_function = almanac.moon_phases(self.ephemeris)
        self._phase_index_function.step_days = 7.0

    def _time(self, instant: Instant) -> Time:
        return self.ts.tt_jd(instant.tt_jd)

    @staticmethod
    def _tt_instant(time: Time) -> Instant:
        return Instant((float(time.tt) - J2000_TT_JD) * 86400.0)

    def require_in_coverage(self, instant: Instant) -> None:
        if not isinstance(instant, Instant):
            raise TypeError("instant must be an Instant")
        if instant.tt_seconds < self._coverage_start.tt_seconds or (
            instant.tt_seconds > self._coverage_end.tt_seconds
        ):
            raise EphemerisRangeError(
                f"{format_instant(instant, scale='TT', ts=self.ts)} is outside the usable "
                f"{self.info.label} coverage "
                f"[{self.info.coverage_start_tt_text}, {self.info.coverage_end_tt_text}]. "
                "No extrapolation is performed; supply a kernel that covers this time."
            )

    def phase_angle_degrees(self, instant: Instant) -> float:
        """Return the geocentric apparent Moon-minus-Sun ecliptic longitude."""

        self.require_in_coverage(instant)
        t = self._time(instant)
        earth = self._earth.at(t)
        _, moon_lon, _ = earth.observe(self._moon).apparent().frame_latlon(ecliptic_frame)
        _, sun_lon, _ = earth.observe(self._sun).apparent().frame_latlon(ecliptic_frame)
        return math.degrees((moon_lon.radians - sun_lon.radians) % math.tau)

    def phase_residual_degrees(self, event: PhaseEvent) -> float:
        """Signed angular residual of an event against its nominal angle."""

        angle = self.phase_angle_degrees(event.instant)
        return ((angle - event.phase.angle_degrees + 180.0) % 360.0) - 180.0

    def _search(self, start: Instant, end: Instant) -> tuple[PhaseEvent, ...]:
        self.require_in_coverage(start)
        self.require_in_coverage(end)
        if end < start:
            raise ValueError("search end precedes start")
        if end == start:
            return ()
        t0 = self._time(start)
        t1 = self._time(end)
        try:
            # 1e-9 day is about 86 microseconds, comfortably below our
            # seconds-level publication precision and float epoch resolution.
            times, phases = find_discrete(t0, t1, self._phase_index_function, epsilon=1e-9)
        except SkyfieldEphemerisRangeError as exc:
            raise EphemerisRangeError(str(exc)) from exc
        raw_events = [
            PhaseEvent(MoonPhase.from_index(int(phase)), self._tt_instant(time))
            for time, phase in zip(times, phases, strict=True)
        ]
        return self._clean_phase_events(raw_events)

    def _clean_phase_events(
        self, raw_events: list[PhaseEvent] | tuple[PhaseEvent, ...]
    ) -> tuple[PhaseEvent, ...]:
        """Collapse quadrant-boundary flapping into one accurate event per root.

        ``almanac.moon_phases`` is an integer step function.  At a true 180°
        crossing its floating-point value can be 2 for a few machine
        timestamps and 1 again for one timestamp before settling at 2.  Skyfield
        may return both transitions as candidates.  Such candidates are always
        within a tiny fraction of a second of each other, whereas real phase
        events are at least several days apart.  For each close-time group we
        evaluate the continuous apparent longitude at the candidates and keep
        the candidate/phase with the smallest angular residual.
        """

        if not raw_events:
            return ()
        ordered = sorted(raw_events, key=lambda event: event.instant.tt_seconds)
        groups: list[list[PhaseEvent]] = []
        current = [ordered[0]]
        first_time = ordered[0].instant.tt_seconds
        for event in ordered[1:]:
            if event.instant.tt_seconds - first_time <= _DUPLICATE_PHASE_TOLERANCE_SECONDS:
                current.append(event)
            else:
                groups.append(current)
                current = [event]
                first_time = event.instant.tt_seconds
        groups.append(current)

        cleaned: list[PhaseEvent] = []
        for group in groups:
            if len(group) == 1:
                cleaned.append(group[0])
                continue
            candidates = []
            for candidate in group:
                angle = self.phase_angle_degrees(candidate.instant)
                for phase in MoonPhase:
                    residual = ((angle - phase.angle_degrees + 180.0) % 360.0) - 180.0
                    candidates.append((abs(residual), candidate.instant, phase))
            best_residual, best_instant, best_phase = min(
                candidates, key=lambda item: (item[0], item[1].tt_seconds)
            )
            if best_residual > _MAX_ROOT_ANGLE_RESIDUAL_DEGREES:
                raise EphemerisRangeError(
                    "could not resolve a unique phase root near "
                    f"{format_instant(best_instant, scale='TT', ts=self.ts)} "
                    f"(best angular residual {best_residual:.6g} degrees)"
                )
            cleaned.append(PhaseEvent(best_phase, best_instant))
        return tuple(cleaned)

    def phases_between(
        self,
        start: Instant,
        end: Instant,
        *,
        include_start: bool = False,
        include_end: bool = False,
    ) -> tuple[PhaseEvent, ...]:
        """Return real phase events in the chosen interval.

        Both ends are excluded by default, giving the usual half-open
        interval.  Use ``include_start=True`` / ``include_end=True`` when the
        caller needs a closed comparison at a boundary.  The internal search
        window is padded by one minute so transitions at a boundary can be
        detected; returned events are filtered against the original bounds.
        """

        self.require_in_coverage(start)
        self.require_in_coverage(end)
        if end < start:
            raise ValueError("phase search end precedes start")
        pad = 60.0
        window_start = Instant(max(self._coverage_start.tt_seconds, start.tt_seconds - pad))
        window_end = Instant(min(self._coverage_end.tt_seconds, end.tt_seconds + pad))
        raw = self._search(window_start, window_end)
        selected = []
        for event in raw:
            value = event.instant.tt_seconds
            after_start = value >= start.tt_seconds if include_start else value > start.tt_seconds
            before_end = value <= end.tt_seconds if include_end else value < end.tt_seconds
            if after_start and before_end:
                selected.append(event)
        return tuple(selected)

    def next_new_moon(self, instant: Instant, *, horizon_days: float = 35.0) -> PhaseEvent:
        """Find the first real new moon at or after *instant*."""

        self.require_in_coverage(instant)
        horizon_end = Instant(min(self._coverage_end.tt_seconds, instant.tt_seconds + horizon_days * 86400.0))
        events = self.phases_between(instant, horizon_end, include_start=True, include_end=True)
        for event in events:
            if event.phase is MoonPhase.NEW_MOON:
                return event
        raise EphemerisRangeError(
            f"no new moon occurs within {horizon_days:g} days at or after "
            f"{format_instant(instant, scale='TT', ts=self.ts)} inside the usable ephemeris range"
        )

    def nearest_new_moon(
        self,
        guess: Instant,
        *,
        half_window_days: float = 5.0,
        fallback_half_window_days: float = 12.0,
    ) -> PhaseEvent:
        """Locate the unique new moon near a search seed.

        The mean-phase polynomial is accurate to about 0.6 days over the full
        DE440 span, so the five-day window is normally sufficient.  A wider
        fallback is used for unusual external kernels; windows remain below
        half a synodic month, so they cannot contain two new moons.
        """

        if half_window_days <= 0 or fallback_half_window_days < half_window_days:
            raise ValueError("invalid new-moon search half-windows")
        for half_window in (half_window_days, fallback_half_window_days):
            window_start = Instant(
                max(self._coverage_start.tt_seconds, guess.tt_seconds - half_window * 86400.0)
            )
            window_end = Instant(min(self._coverage_end.tt_seconds, guess.tt_seconds + half_window * 86400.0))
            if window_end <= window_start:
                continue
            candidates = [
                event for event in self._search(window_start, window_end) if event.phase is MoonPhase.NEW_MOON
            ]
            if candidates:
                return min(
                    candidates,
                    key=lambda event: abs(event.instant.tt_seconds - guess.tt_seconds),
                )
        raise EphemerisRangeError(
            f"no real new moon is available near the requested month seed "
            f"{format_instant(guess, scale='TT', ts=self.ts)} within the usable coverage "
            f"[{self.info.coverage_start_tt_text}, {self.info.coverage_end_tt_text}]"
        )


__all__ = [
    "DEFAULT_COVERAGE_MARGIN_DAYS",
    "DEFAULT_EPHEMERIS_FILENAME",
    "DEFAULT_EPHEMERIS_SHA256",
    "DEFAULT_EPHEMERIS_SIZE",
    "DEFAULT_EPHEMERIS_TIMEOUT_SECONDS",
    "DEFAULT_EPHEMERIS_URL",
    "DEFAULT_EPHEMERIS_URLS",
    "EPHEMERIS_ENV_VAR",
    "EPHEMERIS_URL_ENV_VAR",
    "EphemerisEngine",
    "EphemerisInfo",
    "MEAN_NEW_MOON_EPOCH_JD",
    "MEAN_SYNODIC_MONTH_DAYS",
    "REFERENCE_EPOCH_TT_SECONDS",
    "default_cache_dir",
    "default_ephemeris_path",
    "download_default_ephemeris",
    "ensure_ephemeris",
    "mean_new_moon_jd",
    "sha256_file",
]
