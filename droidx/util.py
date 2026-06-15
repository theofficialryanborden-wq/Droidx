"""Small shared helpers: logging, subprocess wrappers, downloads."""

import ctypes
import logging
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional, Sequence

from . import paths

# CREATE_NO_WINDOW so spawned console tools don't flash terminals in the GUI.
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

_logger: Optional[logging.Logger] = None


def get_logger() -> logging.Logger:
    global _logger
    if _logger is not None:
        return _logger
    paths.ensure_dirs()
    logger = logging.getLogger("droidx")
    logger.setLevel(logging.DEBUG)
    if not logger.handlers:
        fh = logging.FileHandler(paths.LOG_FILE, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(fh)
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        logger.addHandler(sh)
    _logger = logger
    return logger


def run(
    cmd: Sequence[str],
    *,
    timeout: Optional[float] = None,
    check: bool = False,
    env: Optional[dict] = None,
    cwd: Optional[Path] = None,
) -> subprocess.CompletedProcess:
    """Run a command, capturing output, without flashing a console window."""
    get_logger().debug("run: %s", " ".join(str(c) for c in cmd))
    proc = subprocess.run(
        [str(c) for c in cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        cwd=str(cwd) if cwd else None,
        creationflags=_NO_WINDOW,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(str(c) for c in cmd)}\n"
            f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
        )
    return proc


def popen(
    cmd: Sequence[str],
    *,
    env: Optional[dict] = None,
    cwd: Optional[Path] = None,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
) -> subprocess.Popen:
    """Spawn a long-running process (e.g. the emulator) detached from a console."""
    get_logger().debug("popen: %s", " ".join(str(c) for c in cmd))
    return subprocess.Popen(
        [str(c) for c in cmd],
        env=env,
        cwd=str(cwd) if cwd else None,
        stdout=stdout,
        stderr=stderr,
        creationflags=_NO_WINDOW,
    )


def host_mem_mb() -> tuple[int, int]:
    """Return (total_mb, available_mb) of physical RAM, or (0, 0) if unknown."""
    if sys.platform != "win32":
        return (0, 0)

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_uint32),
            ("dwMemoryLoad", ctypes.c_uint32),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("ullTotalPageFile", ctypes.c_uint64),
            ("ullAvailPageFile", ctypes.c_uint64),
            ("ullTotalVirtual", ctypes.c_uint64),
            ("ullAvailVirtual", ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]

    status = MemoryStatusEx()
    status.dwLength = ctypes.sizeof(MemoryStatusEx)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return (0, 0)
    mib = 1024 * 1024
    return (int(status.ullTotalPhys // mib), int(status.ullAvailPhys // mib))


ProgressCb = Optional[Callable[[str, float], None]]


def download(url: str, dest: Path, progress: ProgressCb = None, label: str = "") -> Path:
    """Download a URL to dest with optional progress callback (label, 0..1)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    get_logger().info("download %s -> %s", url, dest)
    req = urllib.request.Request(url, headers={"User-Agent": "DroidX"})
    with urllib.request.urlopen(req) as resp:  # noqa: S310 (trusted URLs only)
        total = int(resp.headers.get("Content-Length", 0))
        read = 0
        chunk = 1024 * 256
        with open(dest, "wb") as fh:
            while True:
                buf = resp.read(chunk)
                if not buf:
                    break
                fh.write(buf)
                read += len(buf)
                if progress and total:
                    progress(label or dest.name, read / total)
    if progress:
        progress(label or dest.name, 1.0)
    return dest


def unzip(archive: Path, dest_dir: Path) -> None:
    get_logger().info("unzip %s -> %s", archive, dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(dest_dir)
