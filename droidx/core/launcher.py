"""Start, stop and monitor emulator instances.

Each instance is pinned to its own even adb console port, which is what
lets many instances run side by side (criterion 4). After an instance
finishes booting, first-boot provisioning (apps + full fingerprint) runs
once.
"""

from __future__ import annotations

import os
import subprocess
import time
from typing import Callable, Optional

from droidx import paths, util
from droidx.core import adb, apps, fingerprints
from droidx.core.instance import Instance, InstanceStore

# instance id -> Popen of a launch from this session. Instances started by
# earlier sessions are still detected through adb.
_procs: dict[str, subprocess.Popen] = {}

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


def start(inst: Instance) -> None:
    """Spawn the emulator for an instance (returns immediately)."""
    if is_running(inst):
        return
    if not paths.EMULATOR_EXE.exists():
        raise LaunchError("Emulator engine is not installed.")
    proc = util.popen(_launch_args(inst), env=_emulator_env())
    _procs[inst.id] = proc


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
        return f"Emulator exited early (code {proc.returncode}). See {paths.LOG_FILE}."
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
    deadline = time.monotonic() + boot_timeout_s
    while True:
        error = launch_failed(inst)
        if error:
            raise LaunchError(error)
        try:
            adb.wait_for_boot(inst.serial, timeout_s=15, poll_s=2)
            break
        except adb.AdbError:
            if time.monotonic() > deadline:
                raise adb.AdbError(
                    f"{inst.name} did not boot within {int(boot_timeout_s)}s."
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
