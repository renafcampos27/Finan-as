"""Stage a checksum-pinned SQLite DLL for the Windows x64 application bundle."""

from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
from urllib.request import urlopen
import zipfile


SQLITE_VERSION = "3.53.4"
# The Python.org CPython 3.15.2 embeddable distribution provides this SQLite
# build with the Windows CPython options. Only its SQLite DLL is used.
SQLITE_DONOR_URL = (
    "https://www.python.org/ftp/python/3.15.2/python-3.15.2-embed-amd64.zip"
)
SQLITE_DONOR_SHA256 = "d012f3aa29cf07436dae8aea1fec0fd195c2612a0b059b1f915ae0afb9ad1f62"
SQLITE_DLL_SHA256 = "73530e8f4555605d716352ee98fe0ce205a09e5eec57e7e6360d4c915efcacd8"
_MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
_DLL_NAME = "sqlite3.dll"

_PROBE = """
import ctypes
import sys

# Load the staged DLL before importing CPython's native SQLite extension.
staged_sqlite = ctypes.WinDLL(sys.argv[1])
import sqlite3

if sqlite3.sqlite_version != sys.argv[2]:
    raise RuntimeError(f"Unexpected SQLite runtime: {sqlite3.sqlite_version}")

with sqlite3.connect(":memory:") as connection:
    options = {row[0] for row in connection.execute("PRAGMA compile_options")}
    required = {
        "DEFAULT_AUTOVACUUM",
        "DEFAULT_RECURSIVE_TRIGGERS",
        "ENABLE_FTS3",
        "ENABLE_FTS4",
        "ENABLE_FTS5",
        "ENABLE_MATH_FUNCTIONS",
        "ENABLE_RTREE",
        "OMIT_AUTOINIT",
        "THREADSAFE=1",
    }
    if not required <= options:
        raise RuntimeError(f"Missing SQLite compile options: {sorted(required - options)}")
    connection.execute("CREATE VIRTUAL TABLE search USING fts5(value, tokenize=trigram)")
    connection.execute("INSERT INTO search VALUES ('carteira')")
    if connection.execute("SELECT value FROM search WHERE search MATCH 'rte'").fetchall() != [("carteira",)]:
        raise RuntimeError("SQLite FTS5 trigram probe failed")
    connection.execute("CREATE VIRTUAL TABLE bounds USING rtree(id, low, high)")
    if connection.execute("SELECT sqrt(4)").fetchone() != (2.0,):
        raise RuntimeError("SQLite math probe failed")
"""


def _validate_runtime(path: Path) -> None:
    completed = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", _PROBE, str(path), SQLITE_VERSION],
        capture_output=True,
        timeout=30,
        check=False,
    )
    if completed.returncode:
        error = completed.stderr.decode(errors="replace").strip()
        raise RuntimeError(f"Cannot use the staged SQLite DLL: {error}")


def prepare_windows_sqlite(output_directory: Path) -> Path:
    """Return a verified Windows x64 sqlite3.dll under the supplied build directory."""
    if sysconfig.get_platform() != "win-amd64":
        raise RuntimeError("Preparing the SQLite DLL requires Windows x64 CPython.")

    directory = Path(output_directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / _DLL_NAME
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == SQLITE_DLL_SHA256:
        _validate_runtime(target)
        return target

    with urlopen(SQLITE_DONOR_URL, timeout=15) as response:
        archive = response.read(_MAX_ARCHIVE_BYTES + 1)
    if len(archive) > _MAX_ARCHIVE_BYTES or hashlib.sha256(archive).hexdigest() != SQLITE_DONOR_SHA256:
        raise RuntimeError("The CPython donor archive failed its pinned SHA-256 verification.")

    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        dll = package.read(_DLL_NAME)
    if hashlib.sha256(dll).hexdigest() != SQLITE_DLL_SHA256:
        raise RuntimeError("The SQLite DLL failed its pinned SHA-256 verification.")

    with tempfile.TemporaryDirectory(prefix="sqlite-dll-", dir=directory) as work:
        staging = Path(work).resolve()
        if staging.parent != directory:
            raise RuntimeError("Unexpected SQLite DLL staging directory.")
        candidate = staging / _DLL_NAME
        candidate.write_bytes(dll)
        _validate_runtime(candidate)
        candidate.replace(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    print(prepare_windows_sqlite(parser.parse_args().output_directory))
