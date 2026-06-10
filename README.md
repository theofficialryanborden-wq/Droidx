# DroidX

A BlueStacks-style Android instance manager for Windows. DroidX runs Android
natively on your PC using Google's official emulator engine with hardware
acceleration (WHPX/HAXM) - no bootable ISO, no separate virtual machine
product to install.

## Features

- **Native Windows app** - downloads the official Android emulator engine,
  ADB and system images straight from Google's servers on first run. No
  Android Studio, no Java required.
- **Multiple instances** - create as many instances as you like and run
  them side by side; each gets its own ADB port.
- **Cloning** - clone an instance with all of its apps and data in one click.
- **Device fingerprints** - present each instance as a real phone (Samsung
  Galaxy S24 Ultra, Galaxy S23, Pixel 7, Pixel 8 Pro, OnePlus 11, Xiaomi 13).
  On rootable images the full build fingerprint is written into the system;
  on Play Store images the display/device profile is applied.
- **Pre-installed apps** - new instances get Google Play Store (from the
  Play system image), F-Droid and Google Photos on first boot.
- **Per-instance hardware settings** - RAM, CPU cores, resolution/DPI,
  GPU mode and storage size, configurable per instance like BlueStacks.

## Requirements

- Windows 10/11, x86_64
- Python 3.10+ (Tkinter included, which is the default for python.org installers)
- Virtualization enabled in BIOS plus the Windows Hypervisor Platform
  feature (or Hyper-V) for hardware acceleration
- Roughly 3 GB of disk space for the engine and one system image, plus
  per-instance data

No third-party Python packages are needed; DroidX uses only the standard
library.

## Quick start

```powershell
git clone https://github.com/<you>/Droidx.git
cd Droidx
python -m droidx
```

On first launch DroidX downloads the emulator engine, platform-tools and a
default Android 14 (Play Store) system image (~2 GB). After that:

1. Click **New instance**, pick a name, device fingerprint, RAM, cores,
   resolution and storage.
2. Click **Start**. The first boot installs F-Droid and Google Photos
   automatically; Play Store ships with the image.
3. Select a stopped instance and click **Clone** to duplicate it, or
   **Settings** to change its hardware.

All data lives under `%LOCALAPPDATA%\DroidX` and never touches an existing
Android SDK installation.

## Image flavors

| Flavor | Play Store | Rootable | Fingerprint spoofing |
| --- | --- | --- | --- |
| Google Play (`google_apis_playstore`) | Yes | No | Display/profile level |
| Google APIs (`google_apis`) | No (F-Droid still installed) | Yes | Full (`ro.build.fingerprint` etc.) |

## Project layout

- `droidx/core/sdk.py` - downloads emulator engine, ADB and system images
- `droidx/core/instance.py` - instance model + `instances.json` store
- `droidx/core/avd.py` - AVD create/clone/reconfigure/delete
- `droidx/core/launcher.py` - start/stop instances, first-boot provisioning
- `droidx/core/fingerprints.py` - device profiles and build.prop spoofing
- `droidx/core/apps.py` - F-Droid / Google Photos install on first boot
- `droidx/gui/` - Tkinter UI (manager, setup flow, dialogs)
