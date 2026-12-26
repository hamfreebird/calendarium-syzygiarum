"""Exceptions raised by :mod:`syzygiarum`."""

from __future__ import annotations


class SyzygiarumError(Exception):
    """Base class for library-specific errors."""


class EphemerisNotConfiguredError(SyzygiarumError, FileNotFoundError):
    """No usable ephemeris file is available locally."""


class EphemerisDownloadError(SyzygiarumError, ConnectionError):
    """Every configured DE440 download source failed."""


class EphemerisFormatError(SyzygiarumError, ValueError):
    """The supplied file is not a usable JPL SPK ephemeris."""


class EphemerisRangeError(SyzygiarumError, ValueError):
    """A requested instant or month lies outside the ephemeris coverage."""


class UnsupportedTimeScaleError(SyzygiarumError, ValueError):
    """A time scale is unavailable for the requested instant."""


class TimeInputError(SyzygiarumError, ValueError):
    """A timestamp is malformed or its time scale is ambiguous."""


class LunarDateError(SyzygiarumError, ValueError):
    """A month number or lunar day number is invalid."""
