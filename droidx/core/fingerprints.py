"""Device fingerprint profiles.

A profile describes a real phone: identity build props plus the panel
geometry. Two layers of spoofing exist:

* Emulator layer (all images): the AVD's lcd width/height/density and the
  device name shown in the emulator window.
* Full layer (rootable ``google_apis`` images only): the ``ro.*`` identity
  props are written into /system/build.prop so apps see the real device's
  model and build fingerprint. Play Store images block root, so only the
  emulator layer applies there.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from droidx.core import adb


@dataclass(frozen=True)
class DeviceProfile:
    id: str
    label: str
    manufacturer: str
    brand: str
    model: str
    device: str
    product: str
    build_id: str
    build_fingerprint: str
    width: int
    height: int
    density: int

    def identity_props(self) -> dict[str, str]:
        """Build-prop overrides that make the system report this device."""
        return {
            "ro.product.manufacturer": self.manufacturer,
            "ro.product.brand": self.brand,
            "ro.product.model": self.model,
            "ro.product.device": self.device,
            "ro.product.name": self.product,
            "ro.product.system.manufacturer": self.manufacturer,
            "ro.product.system.brand": self.brand,
            "ro.product.system.model": self.model,
            "ro.product.system.device": self.device,
            "ro.product.system.name": self.product,
            "ro.product.vendor.manufacturer": self.manufacturer,
            "ro.product.vendor.brand": self.brand,
            "ro.product.vendor.model": self.model,
            "ro.product.vendor.device": self.device,
            "ro.product.vendor.name": self.product,
            "ro.build.id": self.build_id,
            "ro.build.display.id": self.build_id,
            "ro.build.product": self.device,
            "ro.build.fingerprint": self.build_fingerprint,
            "ro.system.build.fingerprint": self.build_fingerprint,
            "ro.vendor.build.fingerprint": self.build_fingerprint,
            "ro.bootimage.build.fingerprint": self.build_fingerprint,
        }


# "default" keeps the stock emulator identity (no spoofing) with a phone-ish
# 1080p panel.
DEFAULT_PROFILE_ID = "default"

PROFILES: dict[str, DeviceProfile] = {
    p.id: p
    for p in (
        DeviceProfile(
            id=DEFAULT_PROFILE_ID,
            label="Default (Android Emulator)",
            manufacturer="Google",
            brand="google",
            model="Android Emulator",
            device="emu64x",
            product="sdk_gphone64_x86_64",
            build_id="",
            build_fingerprint="",
            width=1080,
            height=2280,
            density=440,
        ),
        DeviceProfile(
            id="s24_ultra",
            label="Samsung Galaxy S24 Ultra",
            manufacturer="samsung",
            brand="samsung",
            model="SM-S928B",
            device="e3q",
            product="e3qxxx",
            build_id="UP1A.231005.007",
            build_fingerprint=(
                "samsung/e3qxxx/e3q:14/UP1A.231005.007/S928BXXU1AXBA:user/release-keys"
            ),
            width=1440,
            height=3120,
            density=505,
        ),
        DeviceProfile(
            id="s23",
            label="Samsung Galaxy S23",
            manufacturer="samsung",
            brand="samsung",
            model="SM-S911B",
            device="dm1q",
            product="dm1qxxx",
            build_id="TP1A.220624.014",
            build_fingerprint=(
                "samsung/dm1qxxx/dm1q:13/TP1A.220624.014/S911BXXU1AWBD:user/release-keys"
            ),
            width=1080,
            height=2340,
            density=425,
        ),
        DeviceProfile(
            id="pixel_7",
            label="Google Pixel 7",
            manufacturer="Google",
            brand="google",
            model="Pixel 7",
            device="panther",
            product="panther",
            build_id="TQ3A.230805.001",
            build_fingerprint=(
                "google/panther/panther:13/TQ3A.230805.001/10316531:user/release-keys"
            ),
            width=1080,
            height=2400,
            density=420,
        ),
        DeviceProfile(
            id="pixel_8_pro",
            label="Google Pixel 8 Pro",
            manufacturer="Google",
            brand="google",
            model="Pixel 8 Pro",
            device="husky",
            product="husky",
            build_id="UD1A.230803.041",
            build_fingerprint=(
                "google/husky/husky:14/UD1A.230803.041/10808477:user/release-keys"
            ),
            width=1344,
            height=2992,
            density=489,
        ),
        DeviceProfile(
            id="oneplus_11",
            label="OnePlus 11",
            manufacturer="OnePlus",
            brand="OnePlus",
            model="CPH2449",
            device="OP594DL1",
            product="CPH2449",
            build_id="TP1A.220905.001",
            build_fingerprint=(
                "OnePlus/CPH2449/OP594DL1:13/TP1A.220905.001/1672220500291:user/release-keys"
            ),
            width=1440,
            height=3216,
            density=525,
        ),
        DeviceProfile(
            id="xiaomi_13",
            label="Xiaomi 13",
            manufacturer="Xiaomi",
            brand="Xiaomi",
            model="2211133C",
            device="fuxi",
            product="fuxi",
            build_id="TKQ1.220905.001",
            build_fingerprint=(
                "Xiaomi/fuxi/fuxi:13/TKQ1.220905.001/V14.0.23.5.8.DEV:user/release-keys"
            ),
            width=1080,
            height=2400,
            density=440,
        ),
    )
}


def get(profile_id: str) -> DeviceProfile:
    return PROFILES.get(profile_id, PROFILES[DEFAULT_PROFILE_ID])


def is_spoofing(profile: DeviceProfile) -> bool:
    return profile.id != DEFAULT_PROFILE_ID and bool(profile.build_fingerprint)


def _merge_build_prop(original: str, overrides: dict[str, str]) -> str:
    """Replace existing keys in build.prop text and append missing ones."""
    remaining = dict(overrides)
    lines: list[str] = []
    for line in original.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                lines.append(f"{key}={remaining.pop(key)}")
                continue
        lines.append(line)
    if remaining:
        lines.append("")
        lines.append("# DroidX device fingerprint overrides")
        for key, value in remaining.items():
            lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


def apply_to_device(serial: str, profile: DeviceProfile) -> bool:
    """Write the profile's identity props into /system/build.prop.

    Requires a rootable image and an emulator started with -writable-system.
    Returns True if build.prop was updated (a reboot is then needed for the
    new ro.* props to take effect), False if the device can't be rooted.
    """
    if not is_spoofing(profile):
        return False
    if not adb.root(serial):
        return False
    if not adb.remount(serial):
        return False
    original = adb.shell(serial, "cat", "/system/build.prop")
    merged = _merge_build_prop(original, profile.identity_props())
    with tempfile.TemporaryDirectory(prefix="droidx_") as tmp:
        local = Path(tmp) / "build.prop"
        local.write_text(merged, encoding="utf-8", newline="\n")
        adb.run("push", str(local), "/system/build.prop", serial=serial, timeout=60)
    adb.shell(serial, "chmod", "644", "/system/build.prop")
    return True
