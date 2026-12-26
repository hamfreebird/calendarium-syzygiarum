from __future__ import annotations

import hashlib
import io
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import syzygiarum.astronomy as astronomy
from syzygiarum import (
    DEFAULT_EPHEMERIS_SHA256,
    DEFAULT_EPHEMERIS_SIZE,
    EphemerisDownloadError,
    EphemerisEngine,
    EphemerisNotConfiguredError,
    EphemerisRangeError,
    Instant,
    download_default_ephemeris,
)


def test_ephemeris_identity_and_coverage(calendar):
    info = calendar.info
    assert info.label == "JPL DE440"
    assert info.filename == "de440.bsp"
    assert info.file_size == DEFAULT_EPHEMERIS_SIZE
    assert info.sha256 == DEFAULT_EPHEMERIS_SHA256
    assert info.coverage_start_tt_text == "1549-12-31T06:00:00 TT"
    assert info.coverage_end_tt_text == "2650-01-24T18:00:00 TT"
    assert info.kernel_start_tdb_jd == 2287184.5
    assert info.kernel_end_tdb_jd == 2688976.5
    assert info.coverage_margin_days == 0.25
    assert info.skyfield_version
    assert info.jplephem_version
    assert info.source_url == "https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de440.bsp"


def test_phase_residuals_are_far_below_a_second(calendar):
    month = calendar.month(0)
    for event in month.events:
        residual = calendar.engine.phase_residual_degrees(event)
        # The root finder stops at about 86 microseconds.  Even at the
        # Moon's fastest relative motion this is below 1e-4 degree.
        assert abs(residual) < 1e-4


def test_engine_half_open_search_and_boundary_flags(calendar):
    engine = calendar.engine
    start = calendar.new_moon(0)
    end = calendar.new_moon(1)
    interior = engine.phases_between(start, end)
    assert [e.phase.name_zh for e in interior] == ["上弦", "望", "下弦"]
    with_start = engine.phases_between(start, end, include_start=True)
    assert [e.phase.name_zh for e in with_start] == ["朔", "上弦", "望", "下弦"]
    with_both = engine.phases_between(start, end, include_start=True, include_end=True)
    assert [e.phase.name_zh for e in with_both] == ["朔", "上弦", "望", "下弦", "朔"]
    assert with_both[0].instant == start
    assert with_both[-1].instant == end


def test_no_extrapolation_beyond_effective_coverage(calendar):
    info = calendar.info
    with pytest.raises(EphemerisRangeError, match="outside the usable"):
        calendar.engine.phase_angle_degrees(info.coverage_start_tt.add_seconds(-1.0))
    with pytest.raises(EphemerisRangeError, match="outside the usable"):
        calendar.engine.phase_angle_degrees(info.coverage_end_tt.add_seconds(1.0))
    with pytest.raises(EphemerisRangeError):
        calendar.month(20000)  # far beyond 2650
    with pytest.raises(EphemerisRangeError):
        calendar.month(-20000)  # far before 1550
    with pytest.raises(EphemerisRangeError):
        calendar.at(Instant.from_tt_jd(2200000.0))


def test_missing_explicit_ephemeris_is_not_silently_downloaded(tmp_path):
    missing = tmp_path / "missing.bsp"
    with pytest.raises(EphemerisNotConfiguredError) as caught:
        EphemerisEngine(missing, download=True)
    assert isinstance(caught.value, FileNotFoundError)


def test_custom_kernel_path_supports_explicit_label(calendar):
    path = Path(calendar.info.path)
    engine = EphemerisEngine(path, download=False, label="DE440 test copy")
    assert engine.info.label == "DE440 test copy"
    assert engine.info.sha256 == DEFAULT_EPHEMERIS_SHA256
    month = calendar.month(0)
    for event in month.events:
        assert abs(engine.phase_residual_degrees(event)) < 1e-4


class _FakeResponse(io.BytesIO):
    def __init__(self, payload: bytes):
        super().__init__(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


def test_default_download_falls_back_to_verified_mirror(monkeypatch, tmp_path):
    payload = b"tiny fake DE440 payload"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(astronomy, "DEFAULT_EPHEMERIS_SIZE", len(payload))
    monkeypatch.setattr(astronomy, "DEFAULT_EPHEMERIS_SHA256", digest)
    monkeypatch.delenv("SYZYGIARUM_EPHEMERIS_URL", raising=False)
    sources = ("https://first.invalid/de440.bsp", "https://mirror.invalid/de440.bsp")
    monkeypatch.setattr(astronomy, "DEFAULT_EPHEMERIS_URLS", sources)
    calls: list[str] = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        if "first.invalid" in request.full_url:
            raise urllib.error.URLError("unreachable")
        return _FakeResponse(payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    target = download_default_ephemeris(tmp_path / "de440.bsp", progress=lambda done, total: None)
    assert target.read_bytes() == payload
    assert calls == list(sources)
    assert not (tmp_path / "de440.bsp.part").exists()


def test_bad_mirror_payload_is_rejected_before_next_source(monkeypatch, tmp_path):
    payload = b"the correct fake DE440 payload"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(astronomy, "DEFAULT_EPHEMERIS_SIZE", len(payload))
    monkeypatch.setattr(astronomy, "DEFAULT_EPHEMERIS_SHA256", digest)
    monkeypatch.delenv("SYZYGIARUM_EPHEMERIS_URL", raising=False)
    sources = ("https://corrupt.invalid/de440.bsp", "https://mirror.invalid/de440.bsp")
    monkeypatch.setattr(astronomy, "DEFAULT_EPHEMERIS_URLS", sources)
    calls: list[str] = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        if "corrupt.invalid" in request.full_url:
            return _FakeResponse(b"wrong bytes")
        return _FakeResponse(payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    target = download_default_ephemeris(tmp_path / "de440.bsp")
    assert target.read_bytes() == payload
    assert calls == list(sources)


def test_download_reports_all_failed_sources_without_leaving_partial_file(monkeypatch, tmp_path):
    monkeypatch.delenv("SYZYGIARUM_EPHEMERIS_URL", raising=False)
    monkeypatch.setattr(
        astronomy,
        "DEFAULT_EPHEMERIS_URLS",
        ("https://one.invalid/de440.bsp", "https://two.invalid/de440.bsp"),
    )

    def fake_urlopen(request, timeout):
        raise urllib.error.URLError("network down")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    target = tmp_path / "de440.bsp"
    with pytest.raises(EphemerisDownloadError, match="one.invalid") as caught:
        download_default_ephemeris(target)
    assert "two.invalid" in str(caught.value)
    assert not target.exists()
    assert not target.with_name(target.name + ".part").exists()


def test_explicit_download_url_does_not_fall_back(monkeypatch, tmp_path):
    monkeypatch.setattr(astronomy, "DEFAULT_EPHEMERIS_URLS", ("https://unused.invalid/de440.bsp",))
    calls: list[str] = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.URLError("explicit source failed")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(EphemerisDownloadError):
        download_default_ephemeris(tmp_path / "de440.bsp", url="https://explicit.invalid/de440.bsp")
    assert calls == ["https://explicit.invalid/de440.bsp"]
