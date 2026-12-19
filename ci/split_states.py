"""Split the Germany Valhalla tile folder into one pack per federal state.

A tile goes into a state's pack when its cell touches the state's area (Geofabrik .poly), so the packs of
neighbouring states overlap at the border and a route across the border works when both are on the phone.
Output: packs/<state>.tar (tile paths as in Valhalla's tile folder: 0/..., 1/..., 2/...).
"""
import os
import sys
import tarfile

from shapely.geometry import Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

SIZES = {0: 4.0, 1: 1.0, 2: 0.25}


def read_poly(path):
    rings, cur, outer, holes = [], None, [], []
    with open(path) as f:
        lines = [l.strip() for l in f if l.strip()]
    i = 1
    while i < len(lines):
        name = lines[i]
        if name == "END":
            break
        pts = []
        i += 1
        while lines[i] != "END":
            x, y = lines[i].split()[:2]
            pts.append((float(x), float(y)))
            i += 1
        (holes if name.startswith("!") else outer).append(Polygon(pts).buffer(0))
        i += 1
    shape = unary_union(outer)
    for h in holes:
        shape = shape.difference(h)
    return shape


def tile_cell(level, tile_id):
    size = SIZES[level]
    cols = int(round(360 / size))
    row, col = divmod(tile_id, cols)
    x0, y0 = -180 + col * size, -90 + row * size
    return box(x0, y0, x0 + size, y0 + size)


def main(tile_dir, poly_dir, out_dir):
    tiles = []
    for root, _, files in os.walk(tile_dir):
        for fn in files:
            if not fn.endswith(".gph"):
                continue
            rel = os.path.relpath(os.path.join(root, fn), tile_dir)
            parts = rel[:-4].split(os.sep)
            level = int(parts[0])
            if level not in SIZES:
                continue
            tiles.append((rel, tile_cell(level, int("".join(parts[1:])))))
    print("tiles", len(tiles))
    os.makedirs(out_dir, exist_ok=True)
    for pf in sorted(os.listdir(poly_dir)):
        state = pf[:-5]
        area = prep(read_poly(os.path.join(poly_dir, pf)).buffer(0.01))
        chosen = [rel for rel, cell in tiles if area.intersects(cell)]
        with tarfile.open(os.path.join(out_dir, state + ".tar"), "w", format=tarfile.GNU_FORMAT) as t:
            for rel in sorted(chosen):
                t.add(os.path.join(tile_dir, rel), arcname=rel)
        print(state, len(chosen), "tiles")


if __name__ == "__main__":
    main(*sys.argv[1:4])
