"""Fail-fast preflight checks for a PyPI release.

Run this before creating the GitHub Release.  It checks version consistency,
the clean tree, accidental credential material, the built distributions and
(optionally) that the target version is not already present on PyPI.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tarfile
import tomllib
import urllib.error
import urllib.request
import zipfile
from email.parser import Parser
from pathlib import Path
from typing import Any

from packaging.utils import canonicalize_name, parse_sdist_filename, parse_wheel_filename

ROOT = Path(__file__).resolve().parents[1]
PROJECT_NAME = "calendarium-syzygiarum"
VERSION_SOURCE = ROOT / "src" / "syzygiarum" / "_version.py"
PYPI_JSON_URL = f"https://pypi.org/pypi/{PROJECT_NAME}/json"
PYPI_PROJECT_URL = f"https://pypi.org/project/{PROJECT_NAME}/"

# A real PyPI API token has this shape.  Keeping the expression here means
# the check can also notice an accidental token in a tracked text file.
TOKEN_PATTERN = re.compile(rb"pypi-[A-Za-z0-9_-]{50,}")
SECRET_FILENAME_PATTERN = re.compile(r"(^|/)(\.pypi_token|pypi[_-]?token|\.env)(\.|$)", re.IGNORECASE)


class ReleaseCheckError(RuntimeError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ReleaseCheckError(message)


def read_source_version() -> str:
    tree = ast.parse(VERSION_SOURCE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets
        ):
            value = ast.literal_eval(node.value)
            require(isinstance(value, str), "__version__ must be a string")
            return value
    raise ReleaseCheckError(f"could not find __version__ in {VERSION_SOURCE}")


def git_output(*arguments: str) -> str:
    return subprocess.check_output(["git", *arguments], cwd=ROOT, text=True, encoding="utf-8").strip()


def check_version_and_tag(version: str, tag: str | None) -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    require(
        "version" in pyproject["project"].get("dynamic", []),
        "pyproject.toml must declare version as dynamic",
    )
    require(
        pyproject["project"].get("name") == PROJECT_NAME,
        f"project name must be {PROJECT_NAME}",
    )
    require(
        pyproject["tool"]["setuptools"]["dynamic"]["version"]["attr"] == "syzygiarum._version.__version__",
        "setuptools dynamic version must read syzygiarum._version.__version__",
    )

    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    require(
        re.search(rf"(?m)^version:\s*[\"']?{re.escape(version)}[\"']?\s*$", citation) is not None,
        f"CITATION.cff version is not {version}",
    )
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    require(
        re.search(rf"(?m)^## \[{re.escape(version)}\]", changelog) is not None,
        f"CHANGELOG.md has no '## [{version}]' section",
    )
    if tag is not None:
        require(
            tag == f"v{version}",
            f"tag {tag!r} does not match package version v{version}",
        )
    print(f"[ok] version {version} is consistent with pyproject, CITATION and CHANGELOG")
    if tag is not None:
        print(f"[ok] release tag {tag} matches the package version")


def check_clean_tree(allow_dirty: bool) -> None:
    if allow_dirty:
        print("[warn] dirty-tree check skipped (--allow-dirty)")
        return
    status = git_output("status", "--porcelain", "--untracked-files=all")
    require(
        status == "",
        "working tree is not clean; commit the release before creating the tag:\n" + status,
    )
    print("[ok] working tree is clean")


def check_no_credentials() -> None:
    tracked = git_output("ls-files", "-z").split("\0")
    tracked = [path for path in tracked if path]
    for path in tracked:
        require(
            SECRET_FILENAME_PATTERN.search(path) is None,
            f"credential-like path is tracked by Git: {path}",
        )
        file_path = ROOT / path
        if not file_path.is_file() or file_path.stat().st_size > 5 * 1024 * 1024:
            continue
        data = file_path.read_bytes()
        require(
            TOKEN_PATTERN.search(data) is None,
            f"possible PyPI API token found in tracked file: {path}",
        )
    local_token = ROOT / ".pypi_token"
    if local_token.exists():
        ignored = subprocess.run(
            ["git", "check-ignore", "-q", local_token.name],
            cwd=ROOT,
            check=False,
        ).returncode
        require(ignored == 0, ".pypi_token exists but is not ignored by Git")
        print("[ok] local .pypi_token exists and is ignored")
    print(f"[ok] no PyPI-token-like material in {len(tracked)} tracked files")


def _metadata_field(metadata: str, name: str) -> str:
    message = Parser().parsestr(metadata)
    value = message.get(name)
    require(value is not None, f"distribution metadata has no {name} field")
    return value.strip()


def _scan_for_secret_in_archive(label: str, filename: str, data: bytes) -> None:
    require(
        SECRET_FILENAME_PATTERN.search(filename) is None,
        f"credential-like file included in {label}: {filename}",
    )
    require(
        Path(filename).name != "de440.bsp" and not filename.lower().endswith(".bsp"),
        f"the DE440 kernel must not be bundled in {label}: {filename}",
    )
    require(
        TOKEN_PATTERN.search(data) is None,
        f"possible PyPI API token found in {label} member {filename}",
    )


def check_distributions(dist_dir: Path, version: str) -> None:
    require(dist_dir.is_dir(), f"distribution directory does not exist: {dist_dir}")
    files = sorted(path for path in dist_dir.iterdir() if path.is_file())
    wheels = [path for path in files if path.suffix == ".whl"]
    sdists = [path for path in files if path.name.endswith(".tar.gz")]
    require(len(wheels) == 1, f"expected exactly one wheel, found {len(wheels)} in {dist_dir}")
    require(len(sdists) == 1, f"expected exactly one sdist, found {len(sdists)} in {dist_dir}")
    require(len(files) == 2, f"unexpected extra distribution files: {[p.name for p in files]}")
    wheel_path, sdist_path = wheels[0], sdists[0]
    project = canonicalize_name(PROJECT_NAME)

    wheel_name, wheel_version, _, _ = parse_wheel_filename(wheel_path.name)
    require(canonicalize_name(wheel_name) == project, f"unexpected wheel project name: {wheel_name}")
    require(str(wheel_version) == version, f"wheel version {wheel_version} != {version}")
    with zipfile.ZipFile(wheel_path) as archive:
        names = archive.namelist()
        require(any(name.endswith(".dist-info/METADATA") for name in names), "wheel has no METADATA")
        require("syzygiarum/__init__.py" in names, "wheel is missing the syzygiarum package")
        metadata_name = next(name for name in names if name.endswith(".dist-info/METADATA"))
        metadata = archive.read(metadata_name).decode("utf-8")
        for name in names:
            _scan_for_secret_in_archive("wheel", name, archive.read(name))
    require(canonicalize_name(_metadata_field(metadata, "Name")) == project, "wheel metadata Name mismatch")
    require(_metadata_field(metadata, "Version") == version, "wheel metadata Version mismatch")
    print(f"[ok] wheel {wheel_path.name}: metadata, name, version and content checks passed")

    sdist_name, sdist_version = parse_sdist_filename(sdist_path.name)
    require(canonicalize_name(sdist_name) == project, f"unexpected sdist project name: {sdist_name}")
    require(str(sdist_version) == version, f"sdist version {sdist_version} != {version}")
    with tarfile.open(sdist_path, "r:gz") as archive:
        members = [member for member in archive.getmembers() if member.isfile()]
        names = [member.name for member in members]
        require(any(name.endswith("/PKG-INFO") for name in names), "sdist has no PKG-INFO")
        require(any(name.endswith("/pyproject.toml") for name in names), "sdist has no pyproject.toml")
        require(
            any(name.endswith("/src/syzygiarum/__init__.py") for name in names),
            "sdist is missing the syzygiarum package",
        )
        metadata_name = next(name for name in names if name.endswith("/PKG-INFO"))
        metadata_bytes = archive.extractfile(metadata_name)
        require(metadata_bytes is not None, "could not read sdist PKG-INFO")
        metadata = metadata_bytes.read().decode("utf-8")
        for member in members:
            extracted = archive.extractfile(member)
            require(extracted is not None, f"could not read sdist member {member.name}")
            _scan_for_secret_in_archive("sdist", member.name, extracted.read())
    require(canonicalize_name(_metadata_field(metadata, "Name")) == project, "sdist metadata Name mismatch")
    require(_metadata_field(metadata, "Version") == version, "sdist metadata Version mismatch")
    print(f"[ok] sdist {sdist_path.name}: metadata, name, version and content checks passed")


def pypi_has_release(version: str) -> bool:
    request = urllib.request.Request(PYPI_JSON_URL, headers={"User-Agent": "syzygiarum-release-check"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload: dict[str, Any] = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise ReleaseCheckError(f"PyPI lookup failed with HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise ReleaseCheckError(f"could not reach PyPI to check version availability: {exc}") from exc
    files = payload.get("releases", {}).get(version, [])
    return bool(files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="release tag, for example v0.1.0")
    parser.add_argument("--dist-dir", type=Path, help="directory containing the wheel and sdist")
    parser.add_argument(
        "--check-pypi",
        action="store_true",
        help="fail if this version is already published on PyPI",
    )
    parser.add_argument("--allow-dirty", action="store_true", help="skip the clean-tree check")
    args = parser.parse_args()
    version = read_source_version()
    check_version_and_tag(version, args.tag)
    check_clean_tree(args.allow_dirty)
    check_no_credentials()
    if args.dist_dir is not None:
        check_distributions(args.dist_dir.resolve(), version)
    if args.check_pypi:
        require(
            not pypi_has_release(version),
            f"{PROJECT_NAME} {version} is already published on PyPI; bump the version first",
        )
        print(f"[ok] {PROJECT_NAME} {version} is not yet published on {PYPI_PROJECT_URL}")
    print(f"release check passed for {PROJECT_NAME} {version}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ReleaseCheckError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
