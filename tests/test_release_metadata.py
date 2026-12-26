from __future__ import annotations

from importlib.metadata import version

import syzygiarum


def test_installed_distribution_version_matches_package():
    assert version("calendarium-syzygiarum") == syzygiarum.__version__
