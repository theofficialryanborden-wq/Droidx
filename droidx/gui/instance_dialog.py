"""Create / edit instance dialog (BlueStacks-style hardware settings)."""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

from droidx import util
from droidx.core import fingerprints, sdk
from droidx.core.instance import Instance, InstanceStore, new_id

RAM_CHOICES_MB = (1024, 2048, 3072, 4096, 6144, 8192, 12288, 16384)
DISK_CHOICES_GB = (4, 8, 16, 32, 64)
GPU_MODES = ("auto", "host", "swiftshader_indirect", "angle_indirect")

RESOLUTION_DEVICE_DEFAULT = "Device profile default"
RESOLUTION_PRESETS: dict[str, tuple[int, int, int]] = {
    "720 x 1280 (320 dpi)": (720, 1280, 320),
    "1080 x 1920 (480 dpi)": (1080, 1920, 480),
    "1080 x 2400 (440 dpi)": (1080, 2400, 440),
    "1440 x 3120 (560 dpi)": (1440, 3120, 560),
}


def _api_label(api: int) -> str:
    return f"Android {sdk.API_TO_ANDROID.get(api, api)} (API {api})"


def _host_cores() -> int:
    return os.cpu_count() or 4


def _max_instance_cores() -> int:
    # Leave the host at least 2 logical cores; giving QEMU every core can
    # starve the Windows scheduler and freeze the desktop.
    return max(1, _host_cores() - 2)


def _ram_choices() -> tuple[int, ...]:
    # Cap a single instance at half of physical RAM so the guest plus
    # emulator overhead can never push the host into a paging stall.
    total_mb, _ = util.host_mem_mb()
    if total_mb <= 0:
        return RAM_CHOICES_MB
    allowed = tuple(c for c in RAM_CHOICES_MB if c <= total_mb // 2)
    return allowed or RAM_CHOICES_MB[:1]


class InstanceDialog(tk.Toplevel):
    """Modal dialog; result is an Instance (new or updated) or None."""

    def __init__(
        self,
        master: tk.Misc,
        store: InstanceStore,
        existing: Optional[Instance] = None,
    ) -> None:
        super().__init__(master)
        self.result: Optional[Instance] = None
        self._store = store
        self._existing = existing
        editing = existing is not None

        self.title("Instance settings" if editing else "New instance")
        self.transient(master)
        self.resizable(False, False)

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        row = 0

        # Name
        ttk.Label(body, text="Name").grid(row=row, column=0, sticky="w", pady=4)
        self._name = tk.StringVar(value=existing.name if existing else self._default_name())
        ttk.Entry(body, textvariable=self._name, width=32).grid(
            row=row, column=1, sticky="ew", pady=4
        )
        row += 1

        # Android version
        installed = sorted(set(sdk.installed_system_images()), reverse=True)
        self._image_options: dict[str, tuple[int, str]] = {}
        for api, tag in installed:
            flavor = sdk.IMAGE_TAGS.get(tag, tag)
            self._image_options[f"{_api_label(api)} - {flavor}"] = (api, tag)
        if not self._image_options:
            self._image_options[_api_label(sdk.SUPPORTED_API_LEVELS[0])] = (
                sdk.SUPPORTED_API_LEVELS[0],
                "google_apis_playstore",
            )

        ttk.Label(body, text="System image").grid(row=row, column=0, sticky="w", pady=4)
        self._image = tk.StringVar()
        image_combo = ttk.Combobox(
            body, textvariable=self._image, state="readonly",
            values=list(self._image_options.keys()), width=40,
        )
        image_combo.grid(row=row, column=1, sticky="ew", pady=4)
        if editing:
            for label, (api, tag) in self._image_options.items():
                if api == existing.api_level and tag == existing.tag:
                    self._image.set(label)
                    break
            image_combo.state(["disabled"])  # image is fixed once created
        if not self._image.get():
            self._image.set(next(iter(self._image_options)))
        row += 1

        # Device fingerprint
        ttk.Label(body, text="Device fingerprint").grid(
            row=row, column=0, sticky="w", pady=4
        )
        self._profile_labels = {
            p.label: p.id for p in fingerprints.PROFILES.values()
        }
        self._profile = tk.StringVar()
        ttk.Combobox(
            body, textvariable=self._profile, state="readonly",
            values=list(self._profile_labels.keys()), width=40,
        ).grid(row=row, column=1, sticky="ew", pady=4)
        current_profile = fingerprints.get(existing.profile_id) if existing else fingerprints.get(
            fingerprints.DEFAULT_PROFILE_ID
        )
        self._profile.set(current_profile.label)
        row += 1

        # RAM
        ttk.Label(body, text="RAM").grid(row=row, column=0, sticky="w", pady=4)
        self._ram_choices = _ram_choices()
        wanted_ram = existing.ram_mb if existing else 4096
        self._ram = tk.IntVar(value=min(wanted_ram, self._ram_choices[-1]))
        ram_frame = ttk.Frame(body)
        ram_frame.grid(row=row, column=1, sticky="ew", pady=4)
        ram_frame.columnconfigure(0, weight=1)
        self._ram_scale = ttk.Scale(
            ram_frame, from_=self._ram_choices[0], to=self._ram_choices[-1],
            command=self._on_ram, orient="horizontal",
        )
        self._ram_scale.set(self._ram.get())
        self._ram_scale.grid(row=0, column=0, sticky="ew")
        self._ram_label = ttk.Label(ram_frame, width=10)
        self._ram_label.grid(row=0, column=1, padx=(8, 0))
        self._update_ram_label()
        row += 1

        # CPU cores
        ttk.Label(body, text="CPU cores").grid(row=row, column=0, sticky="w", pady=4)
        max_cores = _max_instance_cores()
        self._cores = tk.IntVar(value=min(existing.cpu_cores if existing else 4, max_cores))
        ttk.Spinbox(
            body, from_=1, to=max_cores, textvariable=self._cores, width=6,
        ).grid(row=row, column=1, sticky="w", pady=4)
        ttk.Label(body, text=f"(host has {_host_cores()}, max {max_cores})").grid(
            row=row, column=1, sticky="e", pady=4
        )
        row += 1

        # Resolution / DPI
        ttk.Label(body, text="Resolution").grid(row=row, column=0, sticky="w", pady=4)
        self._resolution = tk.StringVar(value=RESOLUTION_DEVICE_DEFAULT)
        ttk.Combobox(
            body, textvariable=self._resolution, state="readonly",
            values=[RESOLUTION_DEVICE_DEFAULT, *RESOLUTION_PRESETS.keys()], width=40,
        ).grid(row=row, column=1, sticky="ew", pady=4)
        if editing:
            for label, (w, h, d) in RESOLUTION_PRESETS.items():
                if (w, h, d) == (existing.width, existing.height, existing.density):
                    self._resolution.set(label)
                    break
        row += 1

        # GPU mode
        ttk.Label(body, text="Graphics (GPU)").grid(row=row, column=0, sticky="w", pady=4)
        self._gpu = tk.StringVar(value=existing.gpu_mode if existing else "auto")
        ttk.Combobox(
            body, textvariable=self._gpu, state="readonly",
            values=list(GPU_MODES), width=40,
        ).grid(row=row, column=1, sticky="ew", pady=4)
        row += 1

        # Storage
        ttk.Label(body, text="Storage").grid(row=row, column=0, sticky="w", pady=4)
        self._disk = tk.IntVar(value=existing.disk_gb if existing else 8)
        ttk.Combobox(
            body, textvariable=self._disk, state="readonly",
            values=[str(g) for g in DISK_CHOICES_GB], width=10,
        ).grid(row=row, column=1, sticky="w", pady=4)
        ttk.Label(body, text="GB").grid(row=row, column=1, sticky="w", padx=(80, 0))
        row += 1

        if editing:
            ttk.Label(
                body,
                text="Note: changing hardware resets any saved snapshot.",
                foreground="#a06000",
            ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(8, 0))
            row += 1

        # Buttons
        btns = ttk.Frame(body)
        btns.grid(row=row, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(btns, text="Cancel", command=self._cancel).pack(side="right")
        ttk.Button(btns, text="Save", command=self._save).pack(
            side="right", padx=(0, 8)
        )

        self.bind("<Return>", lambda _e: self._save())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.grab_set()
        self._name_focus()

    def _name_focus(self) -> None:
        self.update_idletasks()
        self.focus_set()

    def _default_name(self) -> str:
        base = "Instance"
        n = 1
        while self._store.name_taken(f"{base} {n}"):
            n += 1
        return f"{base} {n}"

    def _on_ram(self, _value: str) -> None:
        # Snap the slider to the nearest allowed RAM choice.
        raw = self._ram_scale.get()
        nearest = min(self._ram_choices, key=lambda c: abs(c - raw))
        self._ram.set(nearest)
        self._update_ram_label()

    def _update_ram_label(self) -> None:
        mb = self._ram.get()
        self._ram_label.configure(text=f"{mb / 1024:.0f} GB" if mb >= 1024 else f"{mb} MB")

    def _save(self) -> None:
        name = self._name.get().strip()
        if not name:
            messagebox.showerror("DroidX", "Please enter a name.", parent=self)
            return
        exclude = self._existing.id if self._existing else ""
        if self._store.name_taken(name, exclude_id=exclude):
            messagebox.showerror("DroidX", "That name is already in use.", parent=self)
            return

        api, tag = self._image_options[self._image.get()]
        profile_id = self._profile_labels[self._profile.get()]
        profile = fingerprints.get(profile_id)

        # The spinbox accepts typed text, so clamp to the host-aware limit.
        try:
            cores = int(self._cores.get())
        except (tk.TclError, ValueError):
            cores = 1
        cores = max(1, min(cores, _max_instance_cores()))

        choice = self._resolution.get()
        if choice in RESOLUTION_PRESETS:
            width, height, density = RESOLUTION_PRESETS[choice]
        else:
            width, height, density = profile.width, profile.height, profile.density

        if self._existing:
            inst = self._existing
            inst.name = name
            inst.profile_id = profile_id
            inst.ram_mb = self._ram.get()
            inst.cpu_cores = cores
            inst.width = width
            inst.height = height
            inst.density = density
            inst.gpu_mode = self._gpu.get()
            inst.disk_gb = int(self._disk.get())
        else:
            inst = Instance(
                id=new_id(),
                name=name,
                api_level=api,
                tag=tag,
                profile_id=profile_id,
                ram_mb=self._ram.get(),
                cpu_cores=cores,
                width=width,
                height=height,
                density=density,
                gpu_mode=self._gpu.get(),
                disk_gb=int(self._disk.get()),
                adb_port=self._store.allocate_port(),
            )
        self.result = inst
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()
