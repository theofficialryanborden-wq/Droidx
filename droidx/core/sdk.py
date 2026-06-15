"""Self-contained Android SDK bootstrapper.

Downloads the emulator engine, platform-tools (adb) and system images
directly from Google's package repository (the same one Android Studio
uses), without requiring Java or sdkmanager. Everything is unpacked into
DroidX's private SDK directory.
"""

from __future__ import annotations

import shutil
import xml.etree.ElementTree as ET
import urllib.request
from pathlib import Path
from typing import Iterator, Optional

from droidx import paths, util

REPO_BASE = "https://dl.google.com/android/repository/"
REPO_XML = REPO_BASE + "repository2-1.xml"
PLATFORM_TOOLS_URL = REPO_BASE + "platform-tools-latest-windows.zip"
SYS_IMG_BASE = REPO_BASE + "sys-img/{tag}/"
SYS_IMG_XML_NAMES = ("sys-img2-3.xml", "sys-img2-2.xml", "sys-img2-1.xml")

# tag -> human label. playstore images include Google Play; google_apis
# images are rootable, which full fingerprint spoofing requires.
IMAGE_TAGS = {
    "google_apis_playstore": "Google Play (Play Store preinstalled)",
    "google_apis": "Google APIs (rootable, full fingerprint spoofing)",
}

SUPPORTED_API_LEVELS = (34, 33, 32, 31, 30)
API_TO_ANDROID = {30: "11", 31: "12", 32: "12L", 33: "13", 34: "14"}

ABI = "x86_64"


class SdkError(RuntimeError):
    pass


def _fetch_xml(url: str) -> ET.Element:
    req = urllib.request.Request(url, headers={"User-Agent": "DroidX"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
        return ET.fromstring(resp.read())


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _iter_named(elem: ET.Element, name: str) -> Iterator[ET.Element]:
    for child in elem.iter():
        if _local(child.tag) == name:
            yield child


def _first_named(elem: ET.Element, name: str) -> Optional[ET.Element]:
    return next(_iter_named(elem, name), None)


def _revision_of(pkg: ET.Element) -> tuple[int, int, int]:
    rev = _first_named(pkg, "revision")
    if rev is None:
        return (0, 0, 0)
    parts = []
    for key in ("major", "minor", "micro"):
        node = _first_named(rev, key)
        parts.append(int(node.text) if node is not None and node.text else 0)
    return tuple(parts)  # type: ignore[return-value]


def _windows_archive_url(pkg: ET.Element) -> Optional[str]:
    for archive in _iter_named(pkg, "archive"):
        host_os = _first_named(archive, "host-os")
        host_arch = _first_named(archive, "host-arch")
        os_ok = host_os is None or (host_os.text or "").strip() == "windows"
        arch_ok = host_arch is None or (host_arch.text or "").strip() in ("x64", "x86_64")
        if os_ok and arch_ok:
            url_node = _first_named(archive, "url")
            if url_node is not None and url_node.text:
                return url_node.text.strip()
    return None


def latest_emulator_url() -> str:
    """Resolve the latest stable emulator-for-Windows zip URL."""
    root = _fetch_xml(REPO_XML)
    best: Optional[tuple[tuple[int, int, int], str]] = None
    for pkg in _iter_named(root, "remotePackage"):
        if pkg.get("path") != "emulator":
            continue
        chan = _first_named(pkg, "channelRef")
        if chan is not None and chan.get("ref") != "channel-0":  # stable only
            continue
        url = _windows_archive_url(pkg)
        if not url:
            continue
        rev = _revision_of(pkg)
        if best is None or rev > best[0]:
            best = (rev, REPO_BASE + url)
    if best is None:
        raise SdkError("Could not find a stable Windows emulator package in Google's repository.")
    return best[1]


def system_image_url(api_level: int, tag: str) -> str:
    """Resolve the download URL for an x86_64 system image."""
    base = SYS_IMG_BASE.format(tag=tag)
    want_path = f"system-images;android-{api_level};{tag};{ABI}"
    last_err: Optional[Exception] = None
    for xml_name in SYS_IMG_XML_NAMES:
        try:
            root = _fetch_xml(base + xml_name)
        except Exception as exc:  # try older index versions
            last_err = exc
            continue
        best: Optional[tuple[tuple[int, int, int], str]] = None
        for pkg in _iter_named(root, "remotePackage"):
            if pkg.get("path") != want_path:
                continue
            chan = _first_named(pkg, "channelRef")
            if chan is not None and chan.get("ref") != "channel-0":
                continue
            url = _windows_archive_url(pkg)
            if not url:
                continue
            rev = _revision_of(pkg)
            if best is None or rev > best[0]:
                best = (rev, base + url)
        if best is not None:
            return best[1]
    raise SdkError(
        f"No system image found for Android API {api_level} / {tag} (x86_64)."
        + (f" Last index error: {last_err}" if last_err else "")
    )


# ---------------------------------------------------------------------------
# Installation (idempotent)
# ---------------------------------------------------------------------------

def platform_tools_installed() -> bool:
    return paths.ADB_EXE.exists()


def emulator_installed() -> bool:
    return paths.EMULATOR_EXE.exists()


# Payload the emulator cannot boot without. Disk cleanup tools tend to
# delete exactly these (large binaries) while leaving the small text files,
# which previously made the image look installed and boot to a black screen.
_IMAGE_PAYLOAD = ("system.img", "vendor.img", "ramdisk.img")


def missing_image_files(api_level: int, tag: str) -> list[str]:
    """Names of essential system-image files that are absent or empty."""
    img_dir = paths.system_image_dir(api_level, tag, ABI)
    missing = [
        name for name in _IMAGE_PAYLOAD
        if not (img_dir / name).exists() or (img_dir / name).stat().st_size == 0
    ]
    if not list(img_dir.glob("kernel-ranchu*")):
        missing.append("kernel-ranchu")
    return missing


def system_image_installed(api_level: int, tag: str) -> bool:
    return not missing_image_files(api_level, tag)


def sdk_ready() -> bool:
    return platform_tools_installed() and emulator_installed()


def install_platform_tools(progress: util.ProgressCb = None) -> None:
    if platform_tools_installed():
        return
    paths.ensure_dirs()
    zip_path = paths.DOWNLOADS_DIR / "platform-tools.zip"
    util.download(PLATFORM_TOOLS_URL, zip_path, progress, "ADB platform-tools")
    # Zip root contains platform-tools/
    util.unzip(zip_path, paths.SDK_DIR)
    zip_path.unlink(missing_ok=True)
    if not platform_tools_installed():
        raise SdkError("platform-tools install failed: adb.exe not found after extraction.")


def install_emulator(progress: util.ProgressCb = None) -> None:
    if emulator_installed():
        return
    paths.ensure_dirs()
    url = latest_emulator_url()
    zip_path = paths.DOWNLOADS_DIR / "emulator.zip"
    util.download(url, zip_path, progress, "Android emulator engine")
    # Zip root contains emulator/
    util.unzip(zip_path, paths.SDK_DIR)
    zip_path.unlink(missing_ok=True)
    if not emulator_installed():
        raise SdkError("Emulator install failed: emulator.exe not found after extraction.")


def install_system_image(api_level: int, tag: str, progress: util.ProgressCb = None) -> None:
    if system_image_installed(api_level, tag):
        return
    paths.ensure_dirs()
    url = system_image_url(api_level, tag)
    zip_path = paths.DOWNLOADS_DIR / f"sysimg-{api_level}-{tag}.zip"
    label = f"Android {API_TO_ANDROID.get(api_level, api_level)} image ({tag})"
    util.download(url, zip_path, progress, label)
    target_parent = paths.system_image_dir(api_level, tag, ABI).parent
    if target_parent.exists():
        shutil.rmtree(target_parent)
    # Zip root contains x86_64/
    util.unzip(zip_path, target_parent)
    zip_path.unlink(missing_ok=True)
    if not system_image_installed(api_level, tag):
        raise SdkError(f"System image install failed for API {api_level} / {tag}.")


def installed_system_images() -> list[tuple[int, str]]:
    """Return [(api_level, tag)] for every installed image."""
    found: list[tuple[int, str]] = []
    if not paths.SYSTEM_IMAGES_DIR.exists():
        return found
    for api_dir in paths.SYSTEM_IMAGES_DIR.iterdir():
        if not api_dir.name.startswith("android-"):
            continue
        try:
            api = int(api_dir.name.split("-", 1)[1])
        except ValueError:
            continue
        for tag_dir in api_dir.iterdir():
            if not missing_image_files(api, tag_dir.name):
                found.append((api, tag_dir.name))
    return found


def accel_check() -> str:
    """Run the emulator's hypervisor diagnostic and return its output."""
    if not emulator_installed():
        return "Emulator engine is not installed yet."
    proc = util.run([paths.EMULATOR_EXE, "-accel-check"], timeout=30)
    return (proc.stdout or "") + (proc.stderr or "")
