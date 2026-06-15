"""Start, stop and monitor emulator instances.

Each instance is pinned to its own even adb console port, which is what
lets many instances run side by side (criterion 4). After an instance
finishes booting, first-boot provisioning (apps + full fingerprint) runs
once.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from droidx import paths, util
from droidx.core import adb, apps, fingerprints, sdk
from droidx.core.instance import Instance, InstanceStore

# instance id -> Popen of a launch from this session. Instances started by
# earlier sessions are still detected through adb.
_procs: dict[str, subprocess.Popen] = {}

# Serializes start() so two rapid clicks can't both pass the running checks
# (a freshly spawned emulator takes seconds to show up on adb).
_start_lock = threading.Lock()

# QEMU/WHPX costs noticeably more host RAM than the guest's -memory value
# (emulator heap, GPU textures, JIT caches).
_MEM_OVERHEAD = 1.5
# Physical RAM to keep free for Windows itself; exhausting it stalls the
# whole machine, not just the emulator.
_MEM_RESERVE_MB = 2048

StatusCb = Optional[Callable[[str], None]]


class LaunchError(RuntimeError):
    pass


def _emulator_env() -> dict[str, str]:
    env = dict(os.environ)
    env["ANDROID_SDK_ROOT"] = str(paths.SDK_DIR)
    env["ANDROID_HOME"] = str(paths.SDK_DIR)
    env["ANDROID_AVD_HOME"] = str(paths.AVD_HOME)
    return env


def _launch_args(inst: Instance) -> list[str]:
    args = [
        str(paths.EMULATOR_EXE),
        "-avd", inst.avd_name,
        "-port", str(inst.adb_port),
        "-cores", str(inst.cpu_cores),
        "-memory", str(inst.ram_mb),
        "-gpu", inst.gpu_mode,
        "-no-boot-anim",
    ]
    profile = fingerprints.get(inst.profile_id)
    if inst.rootable and fingerprints.is_spoofing(profile):
        # Needed so adb remount can rewrite /system/build.prop. Quickboot
        # snapshots don't mix with a writable system partition.
        args += ["-writable-system", "-no-snapshot"]
    return args


def is_running(inst: Instance) -> bool:
    return adb.devices().get(inst.serial, "") in ("device", "offline", "unauthorized")


def running_serials() -> set[str]:
    return {s for s, state in adb.devices().items() if state == "device"}


def _check_host_memory(inst: Instance) -> None:
    total_mb, avail_mb = util.host_mem_mb()
    if total_mb <= 0:
        return  # unknown host memory; don't block the launch
    needed_mb = int(inst.ram_mb * _MEM_OVERHEAD)
    if avail_mb - needed_mb < _MEM_RESERVE_MB:
        raise LaunchError(
            f"Not enough free memory to start '{inst.name}': it needs about "
            f"{needed_mb} MB (instance RAM plus emulator overhead) and Windows "
            f"needs {_MEM_RESERVE_MB} MB headroom, but only {avail_mb} MB is "
            "free. Stop other instances or lower this instance's RAM."
        )


def emulator_log_path(inst: Instance) -> Path:
    return paths.LOGS_DIR / f"{inst.avd_name}.log"


def _check_system_image(inst: Instance) -> None:
    missing = sdk.missing_image_files(inst.api_level, inst.tag)
    if missing:
        android = sdk.API_TO_ANDROID.get(inst.api_level, inst.api_level)
        raise LaunchError(
            f"The Android {android} system image is incomplete: "
            f"{', '.join(missing)} missing from disk (a disk cleanup may have "
            "removed large files). Re-download it via Manage images, then "
            "start the instance again."
        )


def start(inst: Instance) -> None:
    """Spawn the emulator for an instance (returns immediately)."""
    with _start_lock:
        proc = _procs.get(inst.id)
        if proc is not None and proc.poll() is None:
            return  # launched this session; may not be visible on adb yet
        if is_running(inst):
            return
        if not paths.EMULATOR_EXE.exists():
            raise LaunchError("Emulator engine is not installed.")
        _check_system_image(inst)
        _check_host_memory(inst)
        paths.ensure_dirs()
        # Keep the emulator's own output; black-screen and crash causes are
        # invisible otherwise.
        with open(emulator_log_path(inst), "w", encoding="utf-8", errors="replace") as log:
            _procs[inst.id] = util.popen(
                _launch_args(inst), env=_emulator_env(),
                stdout=log, stderr=subprocess.STDOUT,
            )


def stop(inst: Instance, timeout_s: float = 30) -> None:
    adb.run_unchecked("emu", "kill", serial=inst.serial, timeout=20)
    proc = _procs.pop(inst.id, None)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not is_running(inst) and (proc is None or proc.poll() is not None):
            return
        time.sleep(1)
    if proc is not None and proc.poll() is None:
        proc.kill()


def launch_failed(inst: Instance) -> Optional[str]:
    """If the emulator process from this session already exited, return why."""
    proc = _procs.get(inst.id)
    if proc is not None and proc.poll() is not None and not is_running(inst):
        _procs.pop(inst.id, None)
        return (
            f"Emulator exited early (code {proc.returncode}). "
            f"See {emulator_log_path(inst)}."
        )
    return None


def wait_and_provision(
    inst: Instance,
    store: InstanceStore,
    status: StatusCb = None,
    boot_timeout_s: float = 900,
) -> Instance:
    """Block until boot completes, then run one-time first-boot work.

    First boot installs F-Droid and Google Photos (Play Store ships in the
    playstore system image). On rootable images with a spoofing profile the
    full fingerprint is written into build.prop and the device reboots once
    so the ro.* props take effect.
    """

    def report(msg: str) -> None:
        util.get_logger().info("[%s] %s", inst.name, msg)
        if status:
            status(msg)

    report("Waiting for Android to boot...")
    start_time = time.monotonic()
    deadline = start_time + boot_timeout_s
    # If the emulator process is alive but the guest never even shows up on
    # adb, the VM isn't booting at all (bad image, no acceleration, ...).
    # Fail fast instead of sitting on a black screen for the full timeout.
    register_deadline = start_time + 180
    seen_on_adb = False
    while True:
        error = launch_failed(inst)
        if error:
            raise LaunchError(error)
        if not seen_on_adb:
            seen_on_adb = inst.serial in adb.devices()
            if not seen_on_adb and time.monotonic() > register_deadline:
                proc = _procs.pop(inst.id, None)
                if proc is not None and proc.poll() is None:
                    proc.kill()  # don't leave a black-screen VM eating RAM
                raise LaunchError(
                    f"{inst.name} never connected to adb; the VM is not "
                    f"booting. See {emulator_log_path(inst)}."
                )
        try:
            adb.wait_for_boot(inst.serial, timeout_s=15, poll_s=2)
            break
        except adb.AdbError:
            if time.monotonic() > deadline:
                stop(inst, timeout_s=10)  # reclaim the stuck VM's resources
                raise adb.AdbError(
                    f"{inst.name} did not boot within {int(boot_timeout_s)}s. "
                    f"See {emulator_log_path(inst)}."
                ) from None

    profile = fingerprints.get(inst.profile_id)
    if inst.rootable and fingerprints.is_spoofing(profile) and not inst.fingerprint_applied:
        report(f"Applying {profile.label} fingerprint...")
        if fingerprints.apply_to_device(inst.serial, profile):
            inst.fingerprint_applied = True
            store.update(inst)
            report("Rebooting to activate fingerprint...")
            adb.run_unchecked("reboot", serial=inst.serial, timeout=30)
            time.sleep(5)
            adb.wait_for_boot(inst.serial, timeout_s=boot_timeout_s)
        else:
            report("Could not root device; using emulator-level fingerprint only.")

    if not inst.first_boot_done:
        report("Installing apps (F-Droid, Google Photos)...")
        apps.provision(inst.serial, status=status)
        inst.first_boot_done = True
        store.update(inst)

    report("Running")
    return inst
