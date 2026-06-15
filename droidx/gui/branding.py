"""DroidX branding graphics (stdlib only)."""

from __future__ import annotations

import math
import struct
import tkinter as tk
import zlib
from tkinter import ttk


def _line_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _cyberpunk_x_intensity(px: float, py: float, size: int) -> float:
    pad = size * 0.16
    x1, y1 = pad, pad
    x2, y2 = size - 1 - pad, size - 1 - pad
    x3, y3 = size - 1 - pad, pad
    x4, y4 = pad, size - 1 - pad

    arm = max(2.0, size * 0.11)
    d = min(
        _line_dist(px, py, x1, y1, x2, y2),
        _line_dist(px, py, x3, y3, x4, y4),
    )

    glow = max(0.0, 1.0 - d / (arm * 2.4))
    core = max(0.0, 1.0 - d / arm)
    mid = size / 2.0
    glitch = 0.0
    for offset in (-size * 0.08, size * 0.08):
        if abs(py - (mid + offset)) < 0.9 and pad < px < size - pad:
            glitch = max(glitch, 0.35)
    return min(1.0, glow * 0.75 + core * 0.55 + glitch)


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def cyberpunk_x_photo(master: tk.Misc, size: int = 40) -> tk.PhotoImage:
    """Raster cyberpunk X for icons and labels."""
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            intensity = _cyberpunk_x_intensity(x + 0.5, y + 0.5, size)
            if intensity <= 0.01:
                rows.extend((0, 0, 0, 0))
                continue
            r = min(255, int(40 + 215 * intensity))
            g = min(255, int(4 + 28 * intensity))
            b = min(255, int(24 + 52 * intensity))
            a = min(255, int(255 * min(1.0, intensity * 1.15)))
            rows.extend((r, g, b, a))

    raw = zlib.compress(bytes(rows), 9)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", raw)
    png += _png_chunk(b"IEND", b"")
    return tk.PhotoImage(master=master, data=png)


def cyberpunk_x_canvas(parent: tk.Misc, size: int = 40, bg: str | None = None) -> tk.Canvas:
    """Vector cyberpunk X with neon glow layers."""
    if bg is None:
        try:
            bg = ttk.Style(parent).lookup("TFrame", "background")
        except tk.TclError:
            bg = ""
        if not bg:
            bg = parent.cget("bg")

    canvas = tk.Canvas(
        parent,
        width=size,
        height=size,
        highlightthickness=0,
        bd=0,
        bg=bg,
    )
    pad = size * 0.18
    x1, y1 = pad, pad
    x2, y2 = size - pad, size - pad

    glow = (
        (8, "#240008"),
        (6, "#5c0018"),
        (4, "#990026"),
        (3, "#d40035"),
        (2, "#ff1744"),
    )
    for width, color in glow:
        canvas.create_line(x1, y1, x2, y2, fill=color, width=width, capstyle=tk.PROJECTING)
        canvas.create_line(x2, y1, x1, y2, fill=color, width=width, capstyle=tk.PROJECTING)

    canvas.create_line(x1, y1, x2, y2, fill="#ff8aa0", width=1, capstyle=tk.PROJECTING)
    canvas.create_line(x2, y1, x1, y2, fill="#ff8aa0", width=1, capstyle=tk.PROJECTING)

    mid = size / 2
    canvas.create_line(size * 0.08, mid, size * 0.28, mid, fill="#ff0033", width=1)
    canvas.create_line(size * 0.72, mid, size * 0.92, mid, fill="#ff0033", width=1)
    notch = size * 0.06
    canvas.create_line(pad - notch, pad, pad + notch, pad, fill="#ff3355", width=2)
    canvas.create_line(size - pad - notch, size - pad, size - pad + notch, size - pad, fill="#ff3355", width=2)
    return canvas


def attach_brand(parent: tk.Misc, text: str = "Droid-X by Ryan Borden") -> tk.Frame:
    """Place the cyberpunk X and label on the right side of a toolbar row."""
    frame = ttk.Frame(parent)
    icon = cyberpunk_x_canvas(frame, size=38)
    icon.pack(side="left", padx=(0, 8))
    tk.Label(
        frame,
        text=text,
        font=("Segoe UI", 13, "bold"),
        fg="#1a4d8f",
    ).pack(side="left")
    return frame
