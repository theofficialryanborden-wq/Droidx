"""Filesystem locations used by DroidX.

Everything lives under %LOCALAPPDATA%/DroidX so the app is fully
self-contained and never touches an existing Android SDK install.
"""

import os
from pathlib import Path

APP_NAME = "DroidX"


def _app_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_NAME


APP_DIR = _app_data_dir()
SDK_DIR = APP_DIR / "sdk"
AVD_HOME = APP_DIR / "avd"
APKS_DIR = APP_DIR / "apks"
DOWNLOADS_DIR = APP_DIR / "downloads"
INSTANCES_FILE = APP_DIR / "instances.json"
LOG_FILE = APP_DIR / "droidx.log"
LOGS_DIR = APP_DIR / "logs"  # per-instance emulator output

EMULATOR_EXE = SDK_DIR / "emulator" / "emulator.exe"
ADB_EXE = SDK_DIR / "platform-tools" / "adb.exe"
SYSTEM_IMAGES_DIR = SDK_DIR / "system-images"


def ensure_dirs() -> None:
    for d in (APP_DIR, SDK_DIR, AVD_HOME, APKS_DIR, DOWNLOADS_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    # The emulator refuses to start without a platforms/ dir in the SDK root.
    (SDK_DIR / "platforms").mkdir(parents=True, exist_ok=True)


def system_image_dir(api_level: int, tag: str, abi: str = "x86_64") -> Path:
    return SYSTEM_IMAGES_DIR / f"android-{api_level}" / tag / abi


def system_image_sysdir(api_level: int, tag: str, abi: str = "x86_64") -> str:
    """Relative path written into AVD config.ini (forward slashes, trailing slash)."""
    return f"system-images/android-{api_level}/{tag}/{abi}/"
