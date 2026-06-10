"""Clone instance dialog: pick a name and optionally a new fingerprint."""

from __future__ import annotations

import copy
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

from droidx.core import fingerprints
from droidx.core.instance import Instance, InstanceStore, new_id


class CloneDialog(tk.Toplevel):
    """Modal dialog; result is the new (cloned) Instance or None."""

    def __init__(self, master: tk.Misc, store: InstanceStore, source: Instance) -> None:
        super().__init__(master)
        self.result: Optional[Instance] = None
        self._store = store
        self._source = source

        self.title(f"Clone '{source.name}'")
        self.transient(master)
        self.resizable(False, False)

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)

        ttk.Label(body, text="New name").grid(row=0, column=0, sticky="w", pady=4)
        self._name = tk.StringVar(value=self._default_name())
        ttk.Entry(body, textvariable=self._name, width=32).grid(
            row=0, column=1, sticky="ew", pady=4
        )

        ttk.Label(body, text="Device fingerprint").grid(
            row=1, column=0, sticky="w", pady=4
        )
        self._profile_labels = {p.label: p.id for p in fingerprints.PROFILES.values()}
        self._profile = tk.StringVar(value=fingerprints.get(source.profile_id).label)
        ttk.Combobox(
            body, textvariable=self._profile, state="readonly",
            values=list(self._profile_labels.keys()), width=36,
        ).grid(row=1, column=1, sticky="ew", pady=4)

        ttk.Label(
            body,
            text="The clone copies all apps and data from the source instance.",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))

        btns = ttk.Frame(body)
        btns.grid(row=3, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(btns, text="Cancel", command=self._cancel).pack(side="right")
        ttk.Button(btns, text="Clone", command=self._ok).pack(side="right", padx=(0, 8))

        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.grab_set()

    def _default_name(self) -> str:
        n = 1
        while self._store.name_taken(f"{self._source.name} (copy {n})"):
            n += 1
        return f"{self._source.name} (copy {n})"

    def _ok(self) -> None:
        name = self._name.get().strip()
        if not name:
            messagebox.showerror("DroidX", "Please enter a name.", parent=self)
            return
        if self._store.name_taken(name):
            messagebox.showerror("DroidX", "That name is already in use.", parent=self)
            return
        profile_id = self._profile_labels[self._profile.get()]
        profile = fingerprints.get(profile_id)

        inst = copy.deepcopy(self._source)
        inst.id = new_id()
        inst.name = name
        inst.adb_port = self._store.allocate_port()
        inst.profile_id = profile_id
        if profile_id != self._source.profile_id:
            inst.width = profile.width
            inst.height = profile.height
            inst.density = profile.density
            # The cloned data still carries the old build.prop edits; the new
            # fingerprint is reapplied on next boot of the clone.
            inst.fingerprint_applied = False
        self.result = inst
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()
