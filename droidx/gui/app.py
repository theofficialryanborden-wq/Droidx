"""DroidX main window: the BlueStacks-style instance manager."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from droidx import paths
from droidx.core import avd, fingerprints, launcher, sdk
from droidx.core.instance import Instance, InstanceStore
from droidx.gui import setup_view
from droidx.gui.branding import attach_brand, cyberpunk_x_photo
from droidx.gui.clone_dialog import CloneDialog
from droidx.gui.instance_dialog import InstanceDialog

POLL_MS = 2000


class DroidXApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("DroidX")
        self.geometry("860x520")
        self.minsize(720, 420)

        self._store = InstanceStore.load()
        self._events: "queue.Queue[Callable[[], None]]" = queue.Queue()
        # instance id -> short status string shown in the list
        self._status: dict[str, str] = {}
        # Latest adb view of running serials, refreshed by a background poll
        # so the UI thread never blocks on subprocess calls.
        self._running: set[str] = set()
        self._poll_busy = False
        self._closing = False
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        try:
            ttk.Style(self).theme_use("vista")
        except tk.TclError:
            pass

        self._brand_icon = cyberpunk_x_photo(self, size=32)
        try:
            self.iconphoto(True, self._brand_icon)
        except tk.TclError:
            pass

        if setup_view.sdk_complete():
            self._build_manager()
        else:
            self._build_setup()

        self._drain_events()

    # -- event marshalling from worker threads to the Tk main loop ----------

    def _post(self, fn: Callable[[], None]) -> None:
        self._events.put(fn)

    def _drain_events(self) -> None:
        while True:
            try:
                fn = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:  # never let a callback kill the loop
                pass
        self.after(80, self._drain_events)

    # -- setup screen -------------------------------------------------------

    def _build_setup(self) -> None:
        self._setup = setup_view.SetupView(self, on_done=self._setup_done)
        self._setup.pack(fill="both", expand=True)

    def _setup_done(self) -> None:
        self._setup.destroy()
        self._build_manager()

    # -- manager screen -----------------------------------------------------

    def _build_manager(self) -> None:
        toolbar = ttk.Frame(self, padding=(10, 8))
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="New instance", command=self._new_instance).pack(
            side="left"
        )
        ttk.Button(toolbar, text="Refresh", command=self._refresh_clicked).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(toolbar, text="Manage images", command=self._manage_images).pack(
            side="left", padx=(8, 0)
        )

        columns = ("name", "device", "specs", "image", "status")
        tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="browse")
        for col, text, width in (
            ("name", "Name", 150),
            ("device", "Device", 160),
            ("specs", "Resources", 140),
            ("image", "Android", 130),
            ("status", "Status", 180),
        ):
            tree.heading(col, text=text)
            tree.column(col, width=width, anchor="w")
        tree.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        tree.bind("<Double-1>", lambda _e: self._start_selected())
        self._tree = tree

        actions = ttk.Frame(self, padding=(10, 4))
        actions.pack(fill="x")
        self._buttons: dict[str, ttk.Button] = {}
        for key, text, cmd in (
            ("start", "Start", self._start_selected),
            ("stop", "Stop", self._stop_selected),
            ("clone", "Clone", self._clone_selected),
            ("settings", "Settings", self._edit_selected),
            ("delete", "Delete", self._delete_selected),
        ):
            btn = ttk.Button(actions, text=text, command=cmd)
            btn.pack(side="left", padx=(0, 8))
            self._buttons[key] = btn

        attach_brand(actions).pack(side="right", padx=(8, 0))

        self._statusbar = ttk.Label(self, anchor="w", padding=(10, 4))
        self._statusbar.pack(fill="x", side="bottom")

        self._refresh()
        self._poll_running()

    # -- helpers ------------------------------------------------------------

    def _selected(self) -> Instance | None:
        sel = self._tree.selection()
        if not sel:
            return None
        return self._store.get(sel[0])

    def _set_status(self, inst_id: str, text: str) -> None:
        self._status[inst_id] = text
        self._post(self._refresh)

    def _refresh(self) -> None:
        running = self._running
        selected = self._tree.selection()
        for item in self._tree.get_children():
            self._tree.delete(item)
        for inst in self._store.instances:
            profile = fingerprints.get(inst.profile_id)
            specs = f"{inst.ram_mb // 1024} GB / {inst.cpu_cores} core"
            android = sdk.API_TO_ANDROID.get(inst.api_level, inst.api_level)
            flavor = "Play" if inst.tag == "google_apis_playstore" else "Root"
            status = self._status.get(inst.id)
            if status is None:
                status = "Running" if inst.serial in running else "Stopped"
            self._tree.insert(
                "", "end", iid=inst.id,
                values=(
                    inst.name,
                    profile.label,
                    specs,
                    f"Android {android} ({flavor})",
                    status,
                ),
            )
        if selected and self._store.get(selected[0]):
            self._tree.selection_set(selected[0])
        self._statusbar.configure(
            text=f"{len(self._store.instances)} instance(s). Data: {paths.APP_DIR}"
        )

    def _refresh_clicked(self) -> None:
        self._refresh()
        self._query_running()

    def _query_running(self) -> None:
        # Query adb on a worker thread; one shared result per tick keeps the
        # UI responsive and avoids spawning adb several times per poll.
        if self._poll_busy:
            return
        self._poll_busy = True

        def work() -> None:
            try:
                running = launcher.running_serials()
            except Exception:
                running = set()
            self._post(lambda: self._apply_running(running))

        threading.Thread(target=work, daemon=True).start()

    def _poll_running(self) -> None:
        self._query_running()
        self.after(POLL_MS, self._poll_running)

    def _apply_running(self, running: set[str]) -> None:
        self._poll_busy = False
        self._running = running
        # Detect externally-closed emulators and clear transient statuses.
        for inst in self._store.instances:
            if inst.serial not in running and self._status.get(inst.id) in (
                "Running",
                None,
            ):
                self._status.pop(inst.id, None)
        self._refresh()

    # -- actions ------------------------------------------------------------

    def _new_instance(self) -> None:
        dialog = InstanceDialog(self, self._store)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        inst = dialog.result
        self._store.add(inst)
        self._refresh()
        self._set_status(inst.id, "Creating AVD...")

        def work() -> None:
            try:
                if not sdk.system_image_installed(inst.api_level, inst.tag):
                    self._set_status(inst.id, "Downloading system image...")
                    sdk.install_system_image(
                        inst.api_level, inst.tag,
                        lambda label, frac: self._set_status(
                            inst.id, f"{label} {int(frac * 100)}%"
                        ),
                    )
                avd.create(inst)
                self._set_status(inst.id, "Stopped")
            except Exception as exc:
                self._set_status(inst.id, f"Error: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _start_selected(self) -> None:
        inst = self._selected()
        if inst is None:
            return
        if inst.serial in self._running:
            return
        if not avd.exists(inst):
            messagebox.showerror(
                "DroidX", "This instance has no AVD yet. Try recreating it.", parent=self
            )
            return
        self._set_status(inst.id, "Starting...")

        def work() -> None:
            try:
                launcher.start(inst)
                launcher.wait_and_provision(
                    inst, self._store,
                    status=lambda msg: self._set_status(inst.id, msg),
                )
                self._set_status(inst.id, "Running")
            except Exception as exc:
                self._set_status(inst.id, f"Error: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _stop_selected(self) -> None:
        inst = self._selected()
        if inst is None:
            return
        self._set_status(inst.id, "Stopping...")

        def work() -> None:
            try:
                launcher.stop(inst)
                self._set_status(inst.id, "Stopped")
            except Exception as exc:
                self._set_status(inst.id, f"Error: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _clone_selected(self) -> None:
        inst = self._selected()
        if inst is None:
            return
        if inst.serial in self._running:
            messagebox.showinfo(
                "DroidX", "Stop the instance before cloning it.", parent=self
            )
            return
        dialog = CloneDialog(self, self._store, inst)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        clone = dialog.result
        self._store.add(clone)
        self._refresh()
        self._set_status(clone.id, "Cloning...")

        def work() -> None:
            try:
                avd.clone(inst, clone)
                self._set_status(clone.id, "Stopped")
            except Exception as exc:
                self._set_status(clone.id, f"Error: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _edit_selected(self) -> None:
        inst = self._selected()
        if inst is None:
            return
        if inst.serial in self._running:
            messagebox.showinfo(
                "DroidX", "Stop the instance before changing its settings.", parent=self
            )
            return
        dialog = InstanceDialog(self, self._store, existing=inst)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        self._store.update(dialog.result)
        try:
            if avd.exists(dialog.result):
                avd.update_hardware(dialog.result)
        except Exception as exc:
            messagebox.showerror("DroidX", str(exc), parent=self)
        self._refresh()

    def _delete_selected(self) -> None:
        inst = self._selected()
        if inst is None:
            return
        if inst.serial in self._running:
            messagebox.showinfo(
                "DroidX", "Stop the instance before deleting it.", parent=self
            )
            return
        if not messagebox.askyesno(
            "DroidX",
            f"Delete '{inst.name}' and all its data? This cannot be undone.",
            parent=self,
        ):
            return
        try:
            avd.delete(inst)
        except Exception:
            pass
        self._store.remove(inst.id)
        self._status.pop(inst.id, None)
        self._refresh()

    def _manage_images(self) -> None:
        ImagesDialog(self)

    # -- shutdown -------------------------------------------------------------

    def _on_close(self) -> None:
        if self._closing:
            return
        running = [i for i in self._store.instances if i.serial in self._running]
        if not running:
            self.destroy()
            return
        answer = messagebox.askyesnocancel(
            "DroidX",
            f"{len(running)} instance(s) are still running.\n\n"
            "Stop them before exiting? Choosing No leaves them running in the\n"
            "background, where they keep using RAM and CPU.",
            parent=self,
        )
        if answer is None:
            return
        if not answer:
            self.destroy()
            return
        self._closing = True
        self._statusbar.configure(text="Stopping running instances...")

        def work() -> None:
            for inst in running:
                try:
                    launcher.stop(inst)
                except Exception:
                    pass
            self._post(self.destroy)

        threading.Thread(target=work, daemon=True).start()


class ImagesDialog(tk.Toplevel):
    """Download additional system images so new instances can use them."""

    def __init__(self, master: DroidXApp) -> None:
        super().__init__(master)
        self.title("System images")
        self.transient(master)
        self.resizable(False, False)
        self.grab_set()

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)

        ttk.Label(
            body, text="Download additional Android system images:",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 8))

        form = ttk.Frame(body)
        form.pack(fill="x")
        ttk.Label(form, text="Version").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self._api = tk.StringVar(value=str(sdk.SUPPORTED_API_LEVELS[0]))
        ttk.Combobox(
            form, textvariable=self._api, state="readonly", width=22,
            values=[
                f"{a}" for a in sdk.SUPPORTED_API_LEVELS
            ],
        ).grid(row=0, column=1, sticky="w")
        ttk.Label(form, text="Flavor").grid(row=1, column=0, sticky="w", padx=(0, 6), pady=6)
        self._tag_labels = {v: k for k, v in sdk.IMAGE_TAGS.items()}
        self._tag = tk.StringVar(value=next(iter(sdk.IMAGE_TAGS.values())))
        ttk.Combobox(
            form, textvariable=self._tag, state="readonly", width=40,
            values=list(sdk.IMAGE_TAGS.values()),
        ).grid(row=1, column=1, sticky="w", pady=6)

        self._progress = ttk.Label(body, text="")
        self._progress.pack(anchor="w", pady=(8, 2))
        self._bar = ttk.Progressbar(body, maximum=1.0, length=360)
        self._bar.pack(fill="x")

        btns = ttk.Frame(body)
        btns.pack(fill="x", pady=(12, 0))
        self._download_btn = ttk.Button(btns, text="Download", command=self._download)
        self._download_btn.pack(side="right")
        ttk.Button(btns, text="Close", command=self.destroy).pack(
            side="right", padx=(0, 8)
        )

        self._installed = ttk.Label(body, text=self._installed_text(), justify="left")
        self._installed.pack(anchor="w", pady=(12, 0))
        self._master = master

    def _installed_text(self) -> str:
        imgs = sdk.installed_system_images()
        if not imgs:
            return "Installed: none"
        parts = [
            f"Android {sdk.API_TO_ANDROID.get(a, a)} ({sdk.IMAGE_TAGS.get(t, t)})"
            for a, t in sorted(set(imgs), reverse=True)
        ]
        return "Installed:\n  " + "\n  ".join(parts)

    def _download(self) -> None:
        api = int(self._api.get())
        tag = self._tag_labels[self._tag.get()]
        self._download_btn.state(["disabled"])

        def progress(label: str, frac: float) -> None:
            def update() -> None:
                self._progress.configure(text=f"{label} {int(frac * 100)}%")
                self._bar.configure(value=frac)

            self.after(0, update)

        def work() -> None:
            try:
                sdk.install_system_image(api, tag, progress)
                self.after(0, self._done)
            except Exception as exc:
                self.after(0, lambda: self._failed(str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _done(self) -> None:
        self._progress.configure(text="Done.")
        self._bar.configure(value=1.0)
        self._installed.configure(text=self._installed_text())
        self._download_btn.state(["!disabled"])

    def _failed(self, message: str) -> None:
        self._progress.configure(text=f"Failed: {message}")
        self._download_btn.state(["!disabled"])


def main() -> None:
    paths.ensure_dirs()
    app = DroidXApp()
    app.mainloop()
