# dental_3d_scans_converter — make raw dental scans printable

Turns a raw intraoral scan (an open surface shell that slicers choke on)
into a watertight solid with a flat base, oriented teeth-up, ready for
FDM printing with no supports. Use it from a **drag-and-drop GUI** or the
command line.

## Install (one time)

Requires Python 3.9+.

    pip install -r requirements.txt

(That covers the pipeline, PNG previews, and drag-and-drop. Drag-and-drop
uses `tkinterdnd2`; if it's missing the GUI still works via the Browse button.)

## GUI (drag and drop)

    python dental_prep_gui.py

Drag one or more scans onto the window (or click **Browse…**), tweak the
options, and hit **Convert**. Each scan becomes a `<name>_print_ready.stl`
next to the original, with a live log of the pipeline.

## CLI

    python dental_prep.py scan.stl

Writes `scan_print_ready.stl` next to the input. Also accepts PLY and OBJ.

## Options

| Flag | What it does |
|---|---|
| `-o out.stl` | choose output filename |
| `--keep 8` | keep exactly 8 mm of model height (shallower, flatter base) |
| `--cut-percentile 90` | keep more of the model (default 75; lower = shallower) |
| `--flip` | use if auto-orientation puts the teeth face-down |
| `--no-cut` | repair only, skip the base cut |
| `--no-orient` | keep the scan's original orientation |
| `--preview` | save a PNG render (top / bottom / side) next to the output |

## Typical workflow

1. `python dental_prep.py scan.stl --preview`
2. Check the preview PNG: teeth up? base acceptable?
   - Upside down → add `--flip`
   - Base too ragged → lower `--cut-percentile` or use `--keep <mm>`
3. Import the `_print_ready.stl` into PrusaSlicer. Supports off,
   0.12–0.16 mm layers, ~15% infill.

## How it works

1. **Diagnose** — counts open edges, checks size sanity (mm units).
2. **Repair** — MeshFix fills every hole, producing a watertight solid.
3. **Orient** — fits a plane to the scan's open rim; the bulk of the
   surface sits on the teeth side of that plane, so that side is
   rotated to face +Z.
4. **Cut** — slices off the ragged rim with a horizontal plane
   (position derived from rim heights) and caps the cut flat.
5. **Export** — centers the model, drops it onto Z=0, verifies
   watertightness, writes the STL.
