"""First-boot app provisioning: F-Droid and Google Photos.

Play Store ships inside the ``google_apis_playstore`` system image, so it
is present from the very first boot without any work here. F-Droid comes
from the official f-droid.org APK. Google Photos isn't redistributed by
Google outside the Play Store, so it's fetched from APKPure's mirror.
APKs are cached in APKS_DIR and shared by every instance.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from droidx import paths, util
from droidx.core import adb

FDROID_PACKAGE = "org.fdroid.fdroid"
FDROID_URL = "https://f-droid.org/F-Droid.apk"
FDROID_APK = "F-Droid.apk"

PHOTOS_PACKAGE = "com.google.android.apps.photos"
PHOTOS_URL = "https://d.apkpure.com/b/APK/com.google.android.apps.photos?version=latest"
PHOTOS_APK = "GooglePhotos.apk"

StatusCb = Optional[Callable[[str], None]]


def _ensure_apk(url: str, filename: str, label: str, status: StatusCb = None) -> Path:
    dest = paths.APKS_DIR / filename
    if dest.exists() and dest.stat().st_size > 0:
        return dest

    def progress(name: str, frac: float) -> None:
        if status:
            status(f"Downloading {label}... {int(frac * 100)}%")

    util.download(url, dest, progress, label)
    return dest


def _install(serial: str, package: str, url: str, filename: str, label: str,
             status: StatusCb = None) -> bool:
    if adb.package_installed(serial, package):
        return True
    log = util.get_logger()
    try:
        apk = _ensure_apk(url, filename, label, status)
    except Exception as exc:
        log.error("download of %s failed: %s", label, exc)
        if status:
            status(f"Could not download {label}: {exc}")
        return False
    try:
        if status:
            status(f"Installing {label}...")
        adb.install_apk(serial, apk)
    except adb.AdbError as exc:
        # A truncated/corrupt cached APK is the usual culprit; drop the cache
        # so the next provisioning attempt re-downloads it.
        log.error("install of %s failed: %s", label, exc)
        apk.unlink(missing_ok=True)
        if status:
            status(f"Could not install {label}: {exc}")
        return False
    return adb.package_installed(serial, package)


def provision(serial: str, status: StatusCb = None) -> dict[str, bool]:
    """Install first-boot apps; returns {label: success}."""
    results = {
        "F-Droid": _install(
            serial, FDROID_PACKAGE, FDROID_URL, FDROID_APK, "F-Droid", status
        ),
        "Google Photos": _install(
            serial, PHOTOS_PACKAGE, PHOTOS_URL, PHOTOS_APK, "Google Photos", status
        ),
    }
    util.get_logger().info("provisioning results for %s: %s", serial, results)
    return results
