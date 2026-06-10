"""First-run setup: hypervisor check and SDK component downloads."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Callable

from droidx.core import sdk

DEFAULT_API = 34
DEFAULT_TAG = "google_apis_playstore"


class SetupView(ttk.Frame):
    """Shown until the emulator engine + adb + one system image exist."""

    def __init__(self, master: tk.Misc, on_done: Callable[[], None]) -> None:
        super().__init__(master, padding=24)
        self._on_done = on_done
        self._building = False

        ttk.Label(self, text="Welcome to DroidX", font=("Segoe UI", 18, "bold")).pack(
            anchor="w"
        )
        ttk.Label(
            self,
            text=(
                "DroidX needs to download the Android emulator engine, ADB and a\n"
                "system image (about 2 GB total) from Google's official servers.\n"
                "Everything is stored privately under %LOCALAPPDATA%\\DroidX."
            ),
            justify="left",
        ).pack(anchor="w", pady=(8, 16))

        accel_frame = ttk.LabelFrame(self, text="Hardware acceleration", padding=8)
        accel_frame.pack(fill="x", pady=(0, 16))
        self._accel_label = ttk.Label(accel_frame, text="Checking...", justify="left")
        self._accel_label.pack(anchor="w")

        self._progress_label = ttk.Label(self, text="")
        self._progress_label.pack(anchor="w")
        self._bar = ttk.Progressbar(self, maximum=1.0)
        self._bar.pack(fill="x", pady=(4, 12))

        self._button = ttk.Button(self, text="Install components", command=self._install)
        self._button.pack(anchor="w")

        threading.Thread(target=self._check_accel, daemon=True).start()

    def _check_accel(self) -> None:
        if not sdk.emulator_installed():
            text = "Will be checked after the emulator engine is installed."
        else:
            text = sdk.accel_check().strip() or "No output from accel-check."
        self.after(0, lambda: self._accel_label.configure(text=text))

    def _install(self) -> None:
        if self._building:
            return
        self._building = True
        self._button.state(["disabled"])
        threading.Thread(target=self._install_worker, daemon=True).start()

    def _progress(self, label: str, frac: float) -> None:
        def update() -> None:
            self._progress_label.configure(text=f"{label}  ({int(frac * 100)}%)")
            self._bar.configure(value=frac)

        self.after(0, update)

    def _install_worker(self) -> None:
        try:
            sdk.install_platform_tools(self._progress)
            sdk.install_emulator(self._progress)
            if not sdk.installed_system_images():
                sdk.install_system_image(DEFAULT_API, DEFAULT_TAG, self._progress)
            self.after(0, self._finished)
        except Exception as exc:
            message = f"Setup failed: {exc}"
            self.after(0, lambda: self._failed(message))

    def _finished(self) -> None:
        self._progress_label.configure(text="Setup complete.")
        self._bar.configure(value=1.0)
        self._on_done()

    def _failed(self, message: str) -> None:
        self._building = False
        self._button.state(["!disabled"])
        self._progress_label.configure(text=message)


def sdk_complete() -> bool:
    return sdk.sdk_ready() and bool(sdk.installed_system_images())
