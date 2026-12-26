"""Wait for a PyPI release and optionally verify installation from PyPI."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def fetch_release(package: str, version: str) -> dict | None:
    url = f"https://pypi.org/pypi/{package}/{version}/json"
    request = urllib.request.Request(url, headers={"User-Agent": "syzygiarum-release-verify"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def wait_for_release(package: str, version: str, timeout: float, interval: float) -> dict:
    deadline = time.monotonic() + timeout
    last_state = "not found"
    while True:
        try:
            payload = fetch_release(package, version)
            if payload is not None:
                urls = payload.get("urls", [])
                if any(item.get("packagetype") == "bdist_wheel" for item in urls) and any(
                    item.get("packagetype") == "sdist" for item in urls
                ):
                    return payload
                last_state = f"release exists but files are not both present yet ({len(urls)} file(s))"
            else:
                last_state = "version not indexed yet"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_state = f"lookup error: {exc}"
        if time.monotonic() >= deadline:
            raise SystemExit(
                f"Timed out after {timeout:g}s waiting for {package} {version} on PyPI: {last_state}"
            )
        print(f"Waiting for PyPI: {last_state}", flush=True)
        time.sleep(interval)


def verify_install(package: str, version: str, ephemeris: str | None) -> None:
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--force-reinstall",
            "--no-deps",
            "--no-cache-dir",
            "--index-url",
            "https://pypi.org/simple",
            f"{package}=={version}",
        ],
        check=True,
    )
    probe = (
        "import sys\n"
        "import syzygiarum\n"
        "from syzygiarum import LunarCalendar\n"
        f"assert syzygiarum.__version__ == {version!r}, syzygiarum.__version__\n"
        "calendar = LunarCalendar(download=False)\n"
        "assert calendar.at('2000-01-07T00:00:00 TT').label == 'M0-D1'\n"
        "print('PyPI install OK:', syzygiarum.__version__, syzygiarum.__file__)\n"
        "print('ephemeris:', calendar.info.path)\n"
    )
    env = os.environ.copy()
    if ephemeris:
        env["SYZYGIARUM_EPHEMERIS"] = str(Path(ephemeris).resolve())
    with tempfile.TemporaryDirectory(prefix="syzygiarum-pypi-verify-") as cwd:
        subprocess.run([sys.executable, "-c", probe], cwd=cwd, env=env, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", default="calendarium-syzygiarum")
    parser.add_argument("--version", required=True)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument(
        "--install",
        action="store_true",
        help="force-install the published version from PyPI and run a smoke test",
    )
    parser.add_argument(
        "--ephemeris",
        help="local DE440 path to use for the post-install smoke test",
    )
    args = parser.parse_args()
    payload = wait_for_release(args.package, args.version, args.timeout, args.interval)
    print(f"PyPI release is live: {payload['info']['project_url']}")
    for item in payload["urls"]:
        print(f"  {item['filename']}  sha256={item['digests']['sha256']}  {item['url']}")
    if args.install:
        verify_install(args.package, args.version, args.ephemeris)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
