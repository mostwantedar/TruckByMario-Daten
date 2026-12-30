#!/usr/bin/env python3
"""Split the map tiles of all regions (planetiler .mbtiles) into one file per region for the app.

usage: split_map.py <all.mbtiles> <folder with the regions' .poly> <out folder>

A tile goes into a region's file when it touches the region's area, so neighbouring regions overlap at the border.
The overview (zoom 0 to 8) of all regions is in every file: the map is never empty when zoomed out.
Output: <region>.map, a SQLite file
  tiles(id, whole, data)  id = one number over all zoom levels (see tile_id, same as MapTiles.java in the app)
                          whole = 1 when the tile lies fully inside the source data; 0 at the outer edge
                          data = gzip compressed vector tile, OpenMapTiles schema
  meta(k, v)
"""
import datetime
import math
import os
import sqlite3
import sys

from shapely.geometry import box
from shapely.ops import unary_union
from shapely.prepared import prep

from split_states import read_poly

OVERVIEW = 8
MAX_BYTES = 2 * 1024 ** 3 - 1  # GitHub takes release files below 2 GiB


def tile_id(z, x, y):
    return ((1 << (2 * z)) - 1) // 3 + (y << z) + x


def cell(z, x, y):
    n = 1 << z

    def lat(row):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * row / n))))

    return box(x / n * 360 - 180, lat(y + 1), (x + 1) / n * 360 - 180, lat(y))


def main(src, poly_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    shapes = {f[:-5]: read_poly(os.path.join(poly_dir, f)) for f in sorted(os.listdir(poly_dir)) if f.endswith(".poly")}
    if not shapes:
        sys.exit("no borders")
    # closes the hairline gaps between the regions, then stays away from the outer edge
    inside = prep(unary_union([a.buffer(0.005) for a in shapes.values()]).buffer(-0.025))
    states = {s: prep(a.buffer(0.01)) for s, a in shapes.items()}
    dbs = {}
    for s in states:
        path = os.path.join(out_dir, s + ".map")
        if os.path.exists(path):
            os.remove(path)
        db = sqlite3.connect(path)
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA page_size=4096;"
                         "CREATE TABLE tiles(id INTEGER PRIMARY KEY, whole INTEGER NOT NULL, data BLOB NOT NULL);"
                         "CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);")
        dbs[s] = db
    count = dict.fromkeys(states, 0)
    overview = 0
    for z, x, row, data in sqlite3.connect(src).execute(
            "SELECT zoom_level, tile_column, tile_row, tile_data FROM tiles"):
        y = (1 << z) - 1 - row  # .mbtiles counts the rows from the south
        c = cell(z, x, y)
        entry = (tile_id(z, x, y), int(inside.contains(c)), data)
        overview += len(data) if z <= OVERVIEW else 0
        for s, area in states.items():
            if z <= OVERVIEW or area.intersects(c):
                dbs[s].execute("INSERT INTO tiles VALUES(?,?,?)", entry)
                count[s] += 1
    print("overview in every file:", overview // 1000000, "MB")
    for s, db in dbs.items():
        db.executemany("INSERT INTO meta VALUES(?,?)", [
            ("built", datetime.date.today().isoformat()), ("schema", "OpenMapTiles"),
            ("data", "OpenStreetMap contributors, ODbL 1.0")])
        db.commit()
        db.close()
        size = os.path.getsize(os.path.join(out_dir, s + ".map"))
        print(s, count[s], "tiles", size // 1000000, "MB")
        if not count[s] or size > MAX_BYTES:
            sys.exit(f"{s}: empty or larger than a release file may be")


if __name__ == "__main__":
    main(*sys.argv[1:4])
