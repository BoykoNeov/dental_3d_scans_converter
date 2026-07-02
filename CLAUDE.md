# CLAUDE.md — dental_3d_scans_converter

Guidance for Claude Code working in this repo. Read before making changes.

## What this project is

A tool that turns a **raw intraoral/dental 3D scan** (an open-shell STL/PLY/OBJ
that slicers can't handle) into a **print-ready, watertight solid** with a flat
base, oriented teeth-up, for FDM 3D printing. Two front-ends over one pipeline:

- `dental_prep.py` — the pipeline + a CLI. Core entry point is
  `process_scan(input_path, ...)`, which takes a `log=` callback and **returns a
  result dict** (`output`, `watertight`, `extents`, `volume_cm3`, `preview`). It
  never calls `sys.exit` or prints on its own — the CLI `main()` is the only
  place that exits.
- `dental_prep_gui.py` — a Tkinter GUI: drag-and-drop (via `tkinterdnd2`) **or**
  Browse, options, background conversion, live log.

## Pipeline (in `process_scan`)

1. **Diagnose** — open edges, watertightness, size sanity (expects mm).
2. **Repair** — MeshFix fills every hole → watertight solid.
3. **Orient** — fit a plane to the scan's open rim; the bulk of the surface is
   the teeth side, rotate it to +Z.
4. **Cut** — slice off the ragged rim horizontally and cap it flat.
5. **Export** — center, drop onto Z=0, write STL.

## Conventions / gotchas

- **Reuse `process_scan`.** Any new front-end (web, batch, etc.) calls it with a
  `log` callback — do not duplicate the pipeline. Keep it side-effect-free
  except for writing the output file and calling `log`.
- **Tkinter is not thread-safe.** Conversion runs on a worker thread; the worker
  must only push strings to `self.log_queue`. All widget updates happen on the
  UI thread via `root.after(...)` (`_drain_log`, `_finish`). Never touch a
  widget from the worker.
- **Drag-and-drop is optional.** `tkinterdnd2` may be missing; the GUI falls
  back to `tkinter.Tk()` + Browse and must keep working. Don't make DnD
  load-bearing.
- **Scans are patient data (PHI).** This is a **public** repo. `.gitignore`
  excludes `*.stl/*.ply/*.obj/*_preview.png/*_print_ready.*`. Never commit a
  scan or a generated model. Check the working tree before `git add`.
- **Python 3.14** is the dev environment here; all deps import cleanly on it.

## Workflow rule for this repo

**Always commit and push** after a working change (user's standing instruction).
Branch off if not on a throwaway; keep commits scoped; push to `origin`.

## Verifying changes

Pipeline: run `process_scan` on a real scan and confirm the result dict
(`watertight: True`, sane `extents`/`volume_cm3`) and that the STL is written.
GUI: it constructs headlessly, but a real drag-drop needs a display — ask the
user to smoke-test drop + Convert if you changed GUI event wiring.
