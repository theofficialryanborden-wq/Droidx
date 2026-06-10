"""Thin wrapper around adb for talking to emulator instances."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from droidx import paths, util


class AdbError(RuntimeError):
    pass


def run(*args: str, serial: Optional[str] = None, timeout: float = 120) -> str:
    cmd: list[str] = [str(paths.ADB_EXE)]
    if serial:
        cmd += ["-s", serial]
    cmd += list(args)
    proc = util.run(cmd, timeout=timeout)
    if proc.returncode != 0:
        raise AdbError(
            f"adb {' '.join(args)} failed ({proc.returncode}): "
            f"{(proc.stderr or proc.stdout or '').strip()}"
        )
    return proc.stdout or ""


def run_unchecked(*args: str, serial: Optional[str] = None, timeout: float = 120) -> tuple[int, str]:
    cmd: list[str] = [str(paths.ADB_EXE)]
    if serial:
        cmd += ["-s", serial]
    cmd += list(args)
    proc = util.run(cmd, timeout=timeout)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def shell(serial: str, *args: str, timeout: float = 120) -> str:
    return run("shell", *args, serial=serial, timeout=timeout)


def getprop(serial: str, prop: str) -> str:
    try:
        return shell(serial, "getprop", prop, timeout=20).strip()
    except (AdbError, RuntimeError):
        return ""


def devices() -> dict[str, str]:
    """Return {serial: state} for all adb-visible devices."""
    try:
        out = run("devices", timeout=20)
    except (AdbError, RuntimeError):
        return {}
    result: dict[str, str] = {}
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            result[parts[0]] = parts[1]
    return result


def wait_for_device(serial: str, timeout: float = 120) -> None:
    run_unchecked("wait-for-device", serial=serial, timeout=timeout)


def wait_for_boot(serial: str, timeout_s: float = 600, poll_s: float = 3.0) -> None:
    """Block until the device has fully booted (sys.boot_completed=1)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        state = devices().get(serial, "")
        if state == "device" and getprop(serial, "sys.boot_completed") == "1":
            return
        time.sleep(poll_s)
    raise AdbError(f"{serial} did not finish booting within {int(timeout_s)}s.")


def install_apk(serial: str, apk: Path, timeout: float = 300) -> None:
    run("install", "-r", "-g", str(apk), serial=serial, timeout=timeout)


def package_installed(serial: str, package: str) -> bool:
    code, out = run_unchecked("shell", "pm", "path", package, serial=serial, timeout=30)
    return code == 0 and "package:" in out


def root(serial: str) -> bool:
    """Restart adbd as root. Returns False on production (Play) builds."""
    code, out = run_unchecked("root", serial=serial, timeout=30)
    if code != 0 or "cannot run as root" in out.lower():
        return False
    time.sleep(2)  # adbd restarts; give it a moment
    wait_for_device(serial, timeout=60)
    return True


def remount(serial: str) -> bool:
    """Remount /system read-write. Needs root + an emulator started with
    -writable-system. Returns True on success."""
    code, out = run_unchecked("remount", serial=serial, timeout=60)
    return code == 0 and "remount succeeded" in out.lower() or code == 0


def disconnect(serial: str) -> None:
    run_unchecked("disconnect", serial, timeout=20)
