#!/usr/bin/env python3
"""Split the map tiles of Germany (planetiler .mbtiles) into one file per federal state for the app.

usage: split_map.py <germany.mbtiles> <folder with the states' .poly> <germany.poly> <out folder>

A tile goes into a state's file when it touches the state's area, so neighbouring states overlap at the border.
The overview (zoom 0 to 8) of all of Germany is in every file: it is small, and the map is never empty when zoomed out.
Output: <state>.map, a SQLite file
  tiles(id, whole, data)  id = one number over all zoom levels (see tile_id, same as MapTiles.java in the app)
                          whole = 1 when the tile lies fully inside the source data; 0 at the edge of Germany
                          data = gzip compressed vector tile, OpenMapTiles schema
  meta(k, v)
"""
import datetime
import math
import os
import sqlite3
import sys

from shapely.geometry import box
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


def main(src, poly_dir, country, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    inside = prep(read_poly(country).buffer(-0.02))
    states = {f[:-5]: prep(read_poly(os.path.join(poly_dir, f)).buffer(0.01))
              for f in sorted(os.listdir(poly_dir)) if f.endswith(".poly")}
    if not states:
        sys.exit("no state borders")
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
    for z, x, row, data in sqlite3.connect(src).execute(
            "SELECT zoom_level, tile_column, tile_row, tile_data FROM tiles"):
        y = (1 << z) - 1 - row  # .mbtiles counts the rows from the south
        c = cell(z, x, y)
        entry = (tile_id(z, x, y), int(inside.contains(c)), data)
        for s, area in states.items():
            if z <= OVERVIEW or area.intersects(c):
                dbs[s].execute("INSERT INTO tiles VALUES(?,?,?)", entry)
                count[s] += 1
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
    main(*sys.argv[1:5])
