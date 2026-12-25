#!/usr/bin/env python3
"""Simplified borders of the 16 federal states for the app (which states a route passes).

usage: grenzen.py <folder with *.poly> <out.json>    {"state": [[[lon,lat],...], ...]}
"""
import json
import os
import sys

from shapely.geometry import MultiPolygon

from split_states import read_poly


def main(folder, out):
    res = {}
    for f in sorted(os.listdir(folder)):
        if not f.endswith(".poly"):
            continue
        shape = read_poly(os.path.join(folder, f)).simplify(0.01)
        parts = shape.geoms if isinstance(shape, MultiPolygon) else [shape]
        res[f[:-5]] = [[[round(x, 3), round(y, 3)] for x, y in p.exterior.coords] for p in parts if p.area > 0.001]
    with open(out, "w") as o:
        json.dump(res, o, separators=(",", ":"))
    print(len(res), "states", os.path.getsize(out) // 1024, "KB")


if __name__ == "__main__":
    main(*sys.argv[1:3])
