#!/usr/bin/env python3
"""
dental_prep_gui.py — drag-and-drop / browse front-end for dental_prep.

Drop one or more raw dental scans (STL/PLY/OBJ) onto the window, or click
Browse to pick them. Set the options, hit Convert, and each scan is turned
into a print-ready `<name>_print_ready.stl` next to the original.

Run:
  python dental_prep_gui.py

Dependencies: everything in requirements.txt. Drag-and-drop needs
`tkinterdnd2`; if it is missing, the window still works with the Browse
button (drag-and-drop is simply disabled).
"""

import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from dental_prep import process_scan

# tkinterdnd2 is optional: with it we get native file drag-and-drop; without
# it the Browse button still provides file selection.
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    _HAS_DND = True
except Exception:
    _HAS_DND = False


SCAN_EXTS = (".stl", ".ply", ".obj")


class Tooltip:
    """Show a small popup with help text while the pointer hovers a widget.

    Pure UI-thread event handling (<Enter>/<Leave>/<Motion>) — no worker
    thread ever touches this, so no thread-safety concerns. The popup is a
    borderless Toplevel created on enter and destroyed on leave, so no
    orphan windows linger.
    """

    def __init__(self, widget, text, delay=400, wraplength=320):
        self.widget = widget
        self.text = text
        self.delay = delay          # ms to hover before the tip appears
        self.wraplength = wraplength
        self._after_id = None
        self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        self._after_id = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self._after_id is not None:
            self.widget.after_cancel(self._after_id)
            self._after_id = None

    def _show(self):
        if self._tip is not None:
            return
        x = self.widget.winfo_rootx() + 16
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self._tip = tk.Toplevel(self.widget)
        self._tip.wm_overrideredirect(True)
        self._tip.wm_geometry(f"+{x}+{y}")
        tk.Label(
            self._tip, text=self.text, justify="left",
            bg="#ffffe0", fg="#1a1a1a", relief="solid", bd=1,
            font=("Segoe UI", 9), wraplength=self.wraplength,
            padx=8, pady=5,
        ).pack()

    def _hide(self, _event=None):
        self._cancel()
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


def _add_help(parent, text):
    """Pack a small 'ⓘ' glyph into `parent` that shows `text` on hover."""
    glyph = tk.Label(parent, text="ⓘ", fg="#2a6bb0", cursor="question_arrow",
                     font=("Segoe UI", 10, "bold"))
    glyph.pack(side="left", padx=(4, 0))
    Tooltip(glyph, text)
    return glyph


class DentalPrepGUI:
    def __init__(self, root):
        self.root = root
        self.files = []               # queued input paths
        self.log_queue = queue.Queue()  # worker thread -> UI thread
        self.busy = False

        root.title("Dental Scan → Print-Ready Converter")
        root.geometry("760x640")
        root.minsize(620, 520)

        self._build_dropzone()
        self._build_filelist()
        self._build_options()
        self._build_actions()
        self._build_log()

        # drain the worker log queue on the UI thread ~20x/sec
        self.root.after(50, self._drain_log)

    # ---------- UI construction ----------

    def _build_dropzone(self):
        self.drop = tk.Label(
            self.root,
            text=("⤓  Drag scan files here  (STL / PLY / OBJ)"
                  if _HAS_DND else
                  "Drag-and-drop unavailable — use Browse below"),
            relief="ridge", bd=2, height=4,
            bg="#eef3f8", fg="#2a4a6b", font=("Segoe UI", 11),
        )
        self.drop.pack(fill="x", padx=12, pady=(12, 6))
        if _HAS_DND:
            self.drop.drop_target_register(DND_FILES)
            self.drop.dnd_bind("<<Drop>>", self._on_drop)

    def _build_filelist(self):
        frame = ttk.LabelFrame(self.root, text="Queued scans")
        frame.pack(fill="both", expand=False, padx=12, pady=6)

        self.listbox = tk.Listbox(frame, height=5, activestyle="none")
        self.listbox.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.listbox.yview)
        sb.pack(side="left", fill="y", pady=6)
        self.listbox.config(yscrollcommand=sb.set)

        btns = ttk.Frame(frame)
        btns.pack(side="left", fill="y", padx=6, pady=6)
        ttk.Button(btns, text="Browse…", command=self._browse).pack(fill="x", pady=2)
        ttk.Button(btns, text="Remove", command=self._remove_selected).pack(fill="x", pady=2)
        ttk.Button(btns, text="Clear", command=self._clear).pack(fill="x", pady=2)

    def _build_options(self):
        frame = ttk.LabelFrame(self.root, text="Options")
        frame.pack(fill="x", padx=12, pady=6)

        # cut percentile
        row = ttk.Frame(frame)
        row.pack(fill="x", padx=8, pady=4)
        ttk.Label(row, text="Cut percentile (higher keeps more model):").pack(side="left")
        self.cut_percentile = tk.DoubleVar(value=75)
        ttk.Scale(row, from_=10, to=95, variable=self.cut_percentile,
                  orient="horizontal", length=180,
                  command=lambda v: self.cut_lbl.config(text=f"{float(v):.0f}")).pack(side="left", padx=8)
        self.cut_lbl = ttk.Label(row, text="75", width=3)
        self.cut_lbl.pack(side="left")
        _add_help(row,
                  "How much of the ragged rim to slice off before capping a "
                  "flat base.\n\nThis is a percentile of the scan's open-edge "
                  "heights: a HIGHER value cuts lower and keeps MORE of the "
                  "model (taller print); a LOWER value cuts higher and removes "
                  "more of the uneven rim (shorter, cleaner base). Ignored when "
                  "“Keep exact height” is on.")

        # keep-mm override
        row2 = ttk.Frame(frame)
        row2.pack(fill="x", padx=8, pady=4)
        self.keep_enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="Keep exact height (mm):",
                        variable=self.keep_enabled).pack(side="left")
        self.keep_mm = tk.DoubleVar(value=8.0)
        ttk.Spinbox(row2, from_=1, to=60, increment=0.5, width=6,
                    textvariable=self.keep_mm).pack(side="left", padx=8)
        ttk.Label(row2, text="(overrides cut percentile)").pack(side="left")
        _add_help(row2,
                  "Force the finished model to be exactly this tall (in mm), "
                  "measured down from the highest tooth.\n\nWhen enabled, the "
                  "base is cut at a fixed height instead of by the cut "
                  "percentile — useful when you want every print the same "
                  "thickness. Leave off to let the percentile decide.")

        # checkboxes
        row3 = ttk.Frame(frame)
        row3.pack(fill="x", padx=8, pady=4)
        self.flip = tk.BooleanVar(value=False)
        self.no_orient = tk.BooleanVar(value=False)
        self.no_cut = tk.BooleanVar(value=False)
        self.preview = tk.BooleanVar(value=False)
        ttk.Checkbutton(row3, text="Flip orientation", variable=self.flip).pack(side="left")
        _add_help(row3,
                  "Turn the model upside down relative to auto-orientation.\n\n"
                  "The tool tries to point the teeth up (+Z) on its own. If it "
                  "guesses wrong and the teeth end up facing the build plate, "
                  "tick this to invert the result.")
        ttk.Checkbutton(row3, text="No auto-orient", variable=self.no_orient).pack(side="left", padx=(12, 0))
        _add_help(row3,
                  "Skip automatic teeth-up orientation entirely and keep the "
                  "scan’s original rotation.\n\nUse this if the scan is already "
                  "oriented the way you want, or if auto-orient is misbehaving "
                  "on an unusual mesh.")
        ttk.Checkbutton(row3, text="No base cut", variable=self.no_cut).pack(side="left", padx=(12, 0))
        _add_help(row3,
                  "Repair the holes into a watertight solid but DON’T slice a "
                  "flat base.\n\nYou get the full closed shell with no flat "
                  "bottom — handy when you only need a sealed model, or want to "
                  "cut the base yourself in a slicer. Disables the cut "
                  "percentile / keep-height settings.")
        ttk.Checkbutton(row3, text="Save preview PNG", variable=self.preview).pack(side="left", padx=(12, 0))
        _add_help(row3,
                  "Also write a PNG image next to the output STL showing top, "
                  "bottom, and side views of the finished model.\n\nA quick way "
                  "to eyeball the result without opening it in a slicer.")

    def _build_actions(self):
        frame = ttk.Frame(self.root)
        frame.pack(fill="x", padx=12, pady=6)
        self.convert_btn = ttk.Button(frame, text="Convert", command=self._start_convert)
        self.convert_btn.pack(side="left")
        self.progress = ttk.Progressbar(frame, mode="indeterminate", length=200)
        self.progress.pack(side="left", padx=12)
        self.status = ttk.Label(frame, text="Ready")
        self.status.pack(side="left")

    def _build_log(self):
        frame = ttk.LabelFrame(self.root, text="Log")
        frame.pack(fill="both", expand=True, padx=12, pady=(6, 12))
        self.logbox = tk.Text(frame, height=10, wrap="word", state="disabled",
                              bg="#1e1e1e", fg="#d4d4d4", font=("Consolas", 9))
        self.logbox.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.logbox.yview)
        sb.pack(side="left", fill="y", pady=6)
        self.logbox.config(yscrollcommand=sb.set)

    # ---------- file management ----------

    def _add_files(self, paths):
        added = 0
        for p in paths:
            p = os.path.normpath(p.strip())
            if not p:
                continue
            if not p.lower().endswith(SCAN_EXTS):
                self._log(f"skipped (not a scan file): {p}")
                continue
            if p in self.files:
                continue
            self.files.append(p)
            self.listbox.insert("end", p)
            added += 1
        if added:
            self.status.config(text=f"{len(self.files)} file(s) queued")

    def _on_drop(self, event):
        # tk returns a brace-wrapped, space-joined list; splitlist handles it
        for p in self.root.tk.splitlist(event.data):
            self._add_files([p])

    def _browse(self):
        paths = filedialog.askopenfilenames(
            title="Select dental scans",
            filetypes=[("3D scans", "*.stl *.ply *.obj"), ("All files", "*.*")],
        )
        if paths:
            self._add_files(paths)

    def _remove_selected(self):
        for i in reversed(self.listbox.curselection()):
            del self.files[i]
            self.listbox.delete(i)

    def _clear(self):
        self.files.clear()
        self.listbox.delete(0, "end")
        self.status.config(text="Ready")

    # ---------- logging (thread-safe) ----------

    def _log(self, msg):
        """Called from any thread — just enqueues; the UI thread renders it."""
        self.log_queue.put(str(msg))

    def _drain_log(self):
        try:
            while True:
                msg = self.log_queue.get_nowait()
                self.logbox.config(state="normal")
                self.logbox.insert("end", msg + "\n")
                self.logbox.see("end")
                self.logbox.config(state="disabled")
        except queue.Empty:
            pass
        self.root.after(50, self._drain_log)

    # ---------- conversion ----------

    def _start_convert(self):
        if self.busy:
            return
        if not self.files:
            self._log("No files queued. Drag scans in or click Browse.")
            return

        self.busy = True
        self.convert_btn.config(state="disabled")
        self.progress.start(12)
        self.status.config(text="Converting…")

        opts = dict(
            keep=(self.keep_mm.get() if self.keep_enabled.get() else None),
            cut_percentile=self.cut_percentile.get(),
            flip=self.flip.get(),
            no_orient=self.no_orient.get(),
            no_cut=self.no_cut.get(),
            preview_png=self.preview.get(),
        )
        files = list(self.files)
        threading.Thread(target=self._worker, args=(files, opts), daemon=True).start()

    def _worker(self, files, opts):
        ok = 0
        for path in files:
            name = os.path.basename(path)
            self._log(f"\n=== {name} ===")
            try:
                result = process_scan(path, log=self._log, **opts)
                tag = "OK" if result["watertight"] else "OK (not fully watertight)"
                self._log(f"[{tag}] -> {result['output']}")
                ok += 1
            except Exception as e:
                self._log(f"[FAILED] {name}: {e}")
        # hand the finish back to the UI thread
        self.root.after(0, lambda: self._finish(ok, len(files)))

    def _finish(self, ok, total):
        self.progress.stop()
        self.convert_btn.config(state="normal")
        self.busy = False
        self.status.config(text=f"Done: {ok}/{total} converted")
        self._log(f"\nFinished: {ok}/{total} succeeded.")


def main():
    root = TkinterDnD.Tk() if _HAS_DND else tk.Tk()
    DentalPrepGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
