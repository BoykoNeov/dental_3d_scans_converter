#!/usr/bin/env python3
"""
dental_prep.py — turn a raw intraoral/dental scan (open-shell STL) into a
print-ready, watertight solid with a flat base, oriented teeth-up.

Pipeline:
  1. Load mesh, report diagnostics (open edges, watertightness, size).
  2. Repair with MeshFix (fills all holes -> watertight solid).
  3. Auto-orient: fit a plane to the original scan rim; the bulk of the
     surface lies on the teeth side, so point that side up (+Z).
  4. Cut a flat base at a chosen height and cap it.
  5. Center on origin, drop onto Z=0, export.

Usage (CLI):
  python dental_prep.py scan.stl                        # auto everything
  python dental_prep.py scan.stl -o model.stl           # choose output name
  python dental_prep.py scan.stl --keep 10              # keep 10 mm of height
  python dental_prep.py scan.stl --cut-percentile 50    # more aggressive cut
  python dental_prep.py scan.stl --flip                 # override auto-orientation
  python dental_prep.py scan.stl --preview              # save a PNG preview

Usage (GUI):
  python dental_prep_gui.py     # drag-and-drop / browse front-end

Programmatic:
  from dental_prep import process_scan
  result = process_scan("scan.stl", log=print)

Dependencies:
  pip install trimesh pymeshfix numpy scipy networkx shapely rtree mapbox_earcut
  (optional, for --preview: matplotlib; for faster preview: fast_simplification)
"""

import argparse
import sys

import numpy as np
import trimesh
import pymeshfix


def _default_log(msg):
    print(f"  {msg}")


def boundary_vertices(mesh):
    """Indices of vertices on open (boundary) edges."""
    edges = mesh.edges_sorted
    unique, counts = np.unique(edges, axis=0, return_counts=True)
    return np.unique(unique[counts == 1])


def diagnose(mesh, log=_default_log):
    bverts = boundary_vertices(mesh)
    log(f"{len(mesh.faces):,} faces, {len(mesh.vertices):,} vertices")
    log(f"bounding box (mm): {np.round(mesh.extents, 1)}")
    log(f"watertight: {mesh.is_watertight}, open boundary vertices: {len(bverts):,}")
    if mesh.extents.max() > 300:
        log("WARNING: model is larger than 300 mm — units may not be mm.")
    if mesh.extents.max() < 5:
        log("WARNING: model is smaller than 5 mm — units may be cm/inches.")
    return bverts


def repair(mesh, log=_default_log):
    """Fill all holes -> watertight solid via MeshFix."""
    fixer = pymeshfix.MeshFix(np.asarray(mesh.vertices), np.asarray(mesh.faces))
    fixer.repair()
    solid = trimesh.Trimesh(fixer.points, fixer.faces)
    solid.process()
    if not solid.is_watertight:
        log("WARNING: mesh still not watertight after repair; result may slice oddly.")
    return solid


def _teeth_normal(rim_points, vertices):
    """Least-squares plane normal of the rim, pointed toward the teeth side."""
    centroid = rim_points.mean(axis=0)
    # plane normal = smallest singular vector of centered rim points
    _, _, vt = np.linalg.svd(rim_points - centroid)
    normal = vt[2]
    # point the normal toward the bulk of the mesh (the teeth side)
    side = np.sign((vertices - centroid) @ normal)
    if side.sum() < 0:
        normal = -normal
    return normal


def auto_orient(solid, rim_points, flip_override=False, log=_default_log):
    """
    Rotate so the teeth face +Z, and return (solid, rotation_matrix).

    Heuristic: the open rim of a dental scan lies on the gingiva/cut side.
    Fit a least-squares plane to the rim; the side of that plane holding
    most of the surface is the teeth side. Rotate that direction to +Z.
    """
    if len(rim_points) < 10:
        log("rim too small for auto-orientation; leaving as-is")
        normal = np.array([0.0, 0.0, 1.0])
    else:
        normal = _teeth_normal(rim_points, solid.vertices)

    # apply --flip at function scope so it overrides even the default normal
    if flip_override:
        normal = -normal
        log("orientation flipped by --flip")

    # rotation taking `normal` to +Z
    rot = trimesh.geometry.align_vectors(normal, [0, 0, 1])
    solid.apply_transform(rot)
    log(f"teeth direction detected: {np.round(normal, 2)} -> rotated to +Z")
    return solid, rot


def cut_base(solid, rim_z, keep=None, cut_percentile=75, log=_default_log):
    """
    Slice off the ragged rim with a horizontal plane and cap it flat.

    keep            : keep exactly this many mm below the highest point.
    cut_percentile  : otherwise cut at this percentile of rim heights
                      (higher percentile = cut lower = keep more model).
    """
    z_top = solid.bounds[1][2]
    if keep is not None:
        z_cut = z_top - keep
    else:
        z_cut = np.percentile(rim_z, 100 - cut_percentile)
    z_min = solid.bounds[0][2]
    z_cut = max(z_cut, z_min + 0.2)  # never cut below the mesh

    log(f"cutting base at Z = {z_cut:.2f} (model height will be {z_top - z_cut:.1f} mm)")
    cut = trimesh.intersections.slice_mesh_plane(
        solid, plane_normal=[0, 0, 1], plane_origin=[0, 0, z_cut], cap=True
    )
    cut.process()

    parts = cut.split(only_watertight=False)
    if len(parts) > 1:
        parts = sorted(parts, key=lambda p: abs(p.volume))
        cut = parts[-1]
        log(f"cut produced {len(parts)} pieces; kept the largest")
    return cut


def preview(mesh, path, log=_default_log):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    dec = mesh
    if len(mesh.faces) > 20000:
        try:
            dec = mesh.simplify_quadric_decimation(face_count=20000)
        except BaseException:
            pass  # preview on full mesh, just slower

    fig = plt.figure(figsize=(16, 5))
    views = [(60, -90, "top"), (-70, -90, "bottom"), (5, -90, "side")]
    for i, (elev, azim, title) in enumerate(views):
        ax = fig.add_subplot(1, 3, i + 1, projection="3d")
        pc = Poly3DCollection(dec.vertices[dec.faces], edgecolor="none")
        light = np.array([0.3, 0.3, 0.9]) if elev > 0 else np.array([0.3, 0.3, -0.9])
        shade = np.clip((dec.face_normals @ light) * 0.5 + 0.5, 0.1, 1.0)
        pc.set_facecolor(plt.cm.bone(shade))
        ax.add_collection3d(pc)
        b = dec.bounds
        ax.set_xlim(b[0][0], b[1][0])
        ax.set_ylim(b[0][1], b[1][1])
        ax.set_zlim(b[0][2], b[1][2])
        ax.view_init(elev=elev, azim=azim)
        ax.set_title(title)
        ax.set_box_aspect(np.array(dec.extents, dtype=float).copy())
        ax.set_axis_off()
    plt.tight_layout()
    plt.savefig(path, dpi=80)
    plt.close(fig)
    log(f"preview saved: {path}")


def default_output(input_path):
    return input_path.rsplit(".", 1)[0] + "_print_ready.stl"


def process_scan(input_path, output_path=None, keep=None, cut_percentile=75,
                 flip=False, no_orient=False, no_cut=False, preview_png=False,
                 log=_default_log):
    """
    Run the full prep pipeline on one scan and write a print-ready STL.

    Returns a dict:
      {output, watertight, extents (mm), volume_cm3, preview}
    Raises on unrecoverable errors (bad file, etc.). Never calls sys.exit and
    never prints on its own beyond the provided `log` callback.
    """
    out = output_path or default_output(input_path)

    log("[1/5] loading + diagnostics")
    mesh = trimesh.load(input_path, force="mesh")
    bverts = diagnose(mesh, log=log)
    rim_points = mesh.vertices[bverts] if len(bverts) else np.empty((0, 3))

    log("[2/5] repairing (filling holes)")
    if mesh.is_watertight:
        log("already watertight, skipping repair")
        solid = mesh
    else:
        solid = repair(mesh, log=log)
        log(f"watertight: {solid.is_watertight}, volume: {solid.volume / 1000:.1f} cm^3")

    log("[3/5] orienting teeth-up")
    if no_orient:
        log("skipped (--no-orient)")
        rim_z = rim_points[:, 2] if len(rim_points) else np.array([solid.bounds[0][2]])
    else:
        solid, rot = auto_orient(solid, rim_points, flip_override=flip, log=log)
        if len(rim_points):
            rim_h = trimesh.transform_points(rim_points, rot)
            rim_z = rim_h[:, 2]
        else:
            rim_z = np.array([solid.bounds[0][2]])

    log("[4/5] cutting flat base")
    if no_cut:
        log("skipped (--no-cut)")
    else:
        solid = cut_base(solid, rim_z, keep=keep, cut_percentile=cut_percentile, log=log)

    log("[5/5] exporting")
    solid.apply_translation([-solid.centroid[0], -solid.centroid[1], -solid.bounds[0][2]])
    log(f"final: watertight={solid.is_watertight}, "
        f"size={np.round(solid.extents, 1)} mm, volume={solid.volume / 1000:.1f} cm^3")
    solid.export(out)
    log(f"wrote: {out}")

    preview_path = None
    if preview_png:
        preview_path = out.rsplit(".", 1)[0] + "_preview.png"
        preview(solid, preview_path, log=log)

    if not solid.is_watertight:
        log("NOTE: result is not fully watertight; try again with --no-cut, or repair")
        log("once more in your slicer (PrusaSlicer: right-click > Fix through Netfabb).")

    return {
        "output": out,
        "watertight": bool(solid.is_watertight),
        "extents": np.round(solid.extents, 1).tolist(),
        "volume_cm3": round(float(solid.volume) / 1000, 1),
        "preview": preview_path,
    }


def main():
    ap = argparse.ArgumentParser(description="Prepare raw dental scan STL for FDM printing.")
    ap.add_argument("input", help="raw scan STL/PLY/OBJ")
    ap.add_argument("-o", "--output", default=None, help="output STL (default: <input>_print_ready.stl)")
    ap.add_argument("--keep", type=float, default=None, help="keep exactly N mm of model height")
    ap.add_argument("--cut-percentile", type=float, default=75,
                    help="cut at this percentile of rim heights; higher keeps more model (default 75)")
    ap.add_argument("--flip", action="store_true", help="flip orientation if auto-detect gets it upside down")
    ap.add_argument("--no-orient", action="store_true", help="skip auto-orientation entirely")
    ap.add_argument("--no-cut", action="store_true", help="repair only, keep full closed shell (no flat base)")
    ap.add_argument("--preview", action="store_true", help="also save a PNG preview next to the output")
    args = ap.parse_args()

    result = process_scan(
        args.input,
        output_path=args.output,
        keep=args.keep,
        cut_percentile=args.cut_percentile,
        flip=args.flip,
        no_orient=args.no_orient,
        no_cut=args.no_cut,
        preview_png=args.preview,
        log=_default_log,
    )

    if not result["watertight"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
