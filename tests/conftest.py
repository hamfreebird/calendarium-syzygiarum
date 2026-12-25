from __future__ import annotations

import os
from pathlib import Path

import pytest

from syzygiarum import LunarCalendar

ROOT = Path(__file__).resolve().parents[1]
LOCAL_DE440 = ROOT / ".cache" / "de440.bsp"
if LOCAL_DE440.is_file():
    os.environ.setdefault("SYZYGIARUM_EPHEMERIS", str(LOCAL_DE440))


@pytest.fixture(scope="session")
def calendar() -> LunarCalendar:
    return LunarCalendar(download=False)


@pytest.fixture(scope="session")
def ts(calendar: LunarCalendar):
    return calendar.ts
