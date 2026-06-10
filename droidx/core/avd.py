"""AVD lifecycle: create, clone, reconfigure and delete.

AVDs are plain directories: a ``<name>.ini`` pointer file next to a
``<name>.avd/`` directory holding ``config.ini`` plus the disk images. We
write those files directly, so no Java/avdmanager is needed. Cloning is a
directory copy (which carries every installed app and all user data) with
the ini files rewritten.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from droidx import paths
from droidx.core import fingerprints, sdk
from droidx.core.instance import Instance


class AvdError(RuntimeError):
    pass


def avd_dir(inst: Instance) -> Path:
    return paths.AVD_HOME / f"{inst.avd_name}.avd"


def avd_ini(inst: Instance) -> Path:
    return paths.AVD_HOME / f"{inst.avd_name}.ini"


def exists(inst: Instance) -> bool:
    return avd_dir(inst).is_dir() and avd_ini(inst).exists()


def _write_ini(path: Path, entries: dict[str, str]) -> None:
    text = "\n".join(f"{k}={v}" for k, v in entries.items()) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def _read_ini(path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    if not path.exists():
        return entries
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            entries[key.strip()] = value.strip()
    return entries


def _root_ini_entries(inst: Instance) -> dict[str, str]:
    return {
        "avd.ini.encoding": "UTF-8",
        "path": str(avd_dir(inst)),
        "path.rel": f"avd/{inst.avd_name}.avd",
        "target": f"android-{inst.api_level}",
    }


def _config_entries(inst: Instance) -> dict[str, str]:
    profile = fingerprints.get(inst.profile_id)
    playstore = inst.tag == "google_apis_playstore"
    return {
        "AvdId": inst.avd_name,
        "avd.ini.displayname": inst.name,
        "avd.ini.encoding": "UTF-8",
        "abi.type": sdk.ABI,
        "hw.cpu.arch": "x86_64",
        "image.sysdir.1": paths.system_image_sysdir(inst.api_level, inst.tag, sdk.ABI),
        "tag.id": inst.tag,
        "tag.display": sdk.IMAGE_TAGS.get(inst.tag, inst.tag),
        "PlayStore.enabled": "true" if playstore else "false",
        # Hardware resources (criterion 7)
        "hw.ramSize": str(inst.ram_mb),
        "hw.cpu.ncore": str(inst.cpu_cores),
        "vm.heapSize": "256",
        "disk.dataPartition.size": f"{inst.disk_gb}G",
        "hw.gpu.enabled": "yes",
        "hw.gpu.mode": inst.gpu_mode,
        # Display (fingerprint panel geometry)
        "hw.lcd.width": str(inst.width),
        "hw.lcd.height": str(inst.height),
        "hw.lcd.density": str(inst.density),
        "hw.device.manufacturer": profile.manufacturer,
        "hw.device.name": profile.label,
        "hw.initialOrientation": "Portrait",
        # Sensible phone defaults
        "hw.keyboard": "yes",
        "hw.mainKeys": "no",
        "hw.dPad": "no",
        "hw.trackBall": "no",
        "hw.sdCard": "yes",
        "sdcard.size": "512M",
        "hw.accelerometer": "yes",
        "hw.gyroscope": "yes",
        "hw.sensors.orientation": "yes",
        "hw.sensors.proximity": "yes",
        "hw.gps": "yes",
        "hw.battery": "yes",
        "hw.audioInput": "yes",
        "hw.audioOutput": "yes",
        "hw.camera.back": "virtualscene",
        "hw.camera.front": "emulated",
        "hw.arc": "false",
        "fastboot.forceColdBoot": "no",
        "runtime.network.latency": "none",
        "runtime.network.speed": "full",
        "showDeviceFrame": "no",
        "skin.dynamic": "yes",
        "skin.name": f"{inst.width}x{inst.height}",
        "skin.path": "_no_skin",
    }


def create(inst: Instance) -> None:
    """Create the AVD for an instance. The image must already be installed."""
    if not sdk.system_image_installed(inst.api_level, inst.tag):
        raise AvdError(
            f"System image for API {inst.api_level} / {inst.tag} is not installed."
        )
    paths.ensure_dirs()
    directory = avd_dir(inst)
    directory.mkdir(parents=True, exist_ok=True)
    _write_ini(directory / "config.ini", _config_entries(inst))
    _write_ini(avd_ini(inst), _root_ini_entries(inst))
    # Seed userdata.img from the system image so first boot starts clean.
    src_userdata = paths.system_image_dir(inst.api_level, inst.tag, sdk.ABI) / "userdata.img"
    dst_userdata = directory / "userdata.img"
    if src_userdata.exists() and not dst_userdata.exists():
        shutil.copy2(src_userdata, dst_userdata)


# Transient files that must not be carried into a clone.
_CLONE_IGNORE = ("*.lock", "snapshots", "*.qcow2.tmp", "tmpAdbCmds")


def clone(src: Instance, dst: Instance) -> None:
    """Copy src's AVD (apps + data included) into a new AVD for dst.

    The source instance must be stopped. dst should already carry its own
    port/name/hardware settings; its config.ini is regenerated from them.
    """
    src_dir = avd_dir(src)
    if not src_dir.is_dir():
        raise AvdError(f"Source AVD not found: {src_dir}")
    dst_dir = avd_dir(dst)
    if dst_dir.exists():
        raise AvdError(f"Target AVD already exists: {dst_dir}")
    shutil.copytree(src_dir, dst_dir, ignore=shutil.ignore_patterns(*_CLONE_IGNORE))
    # Regenerate identity/hardware config for the clone; keep the data images.
    _write_ini(dst_dir / "config.ini", _config_entries(dst))
    _write_ini(avd_ini(dst), _root_ini_entries(dst))
    # Multi-instance: hardware-qemu.ini caches absolute paths of the source
    # AVD; drop it so the emulator regenerates it on first launch.
    (dst_dir / "hardware-qemu.ini").unlink(missing_ok=True)


def update_hardware(inst: Instance) -> None:
    """Rewrite config.ini after the user edits RAM/cores/display settings."""
    directory = avd_dir(inst)
    if not directory.is_dir():
        raise AvdError(f"AVD not found: {directory}")
    _write_ini(directory / "config.ini", _config_entries(inst))
    _write_ini(avd_ini(inst), _root_ini_entries(inst))
    # Snapshots are invalid once the virtual hardware changes.
    snapshots = directory / "snapshots"
    if snapshots.is_dir():
        shutil.rmtree(snapshots, ignore_errors=True)
    (directory / "hardware-qemu.ini").unlink(missing_ok=True)


def delete(inst: Instance) -> None:
    shutil.rmtree(avd_dir(inst), ignore_errors=True)
    avd_ini(inst).unlink(missing_ok=True)


def display_name(inst: Instance) -> str:
    return _read_ini(avd_dir(inst) / "config.ini").get("avd.ini.displayname", inst.name)
