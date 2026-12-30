#!/usr/bin/env python3
"""Offline address file of one region: places, streets and house numbers.

usage: build_adressen.py <filtered.osm.pbf> <out.db>
Input: OpenStreetMap extract holding addr:housenumber objects, named highways, place nodes
and associatedStreet relations (France: the street name is often only there).

Tables
  streets(id, name, city, plz, lat, lon, nums)   name '' = the place itself
      nums: zlib-compressed text "number:dlat:dlon;..." - offsets from lat/lon in 1/100000 degree
  streets_fts(t)  FTS4, docid = streets.id; t = name, city, plz (ß written as ss), then other
      spellings the search should find: Lodz for Łódź, Genf for Genève
  meta(k, v)
"""
import datetime
import math
import os
import sqlite3
import sys
import zlib
from collections import defaultdict

import osmium

PLACE_KINDS = {"city", "town", "village", "suburb", "hamlet"}
ROADS = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
         "living_street", "service", "road", "pedestrian", "busway"}


# the place's name in the languages drivers type; added to the search words only, never shown
OTHER_NAMES = ("name:de", "name:en", "name:fr", "name:ro")
# letters that are not "letter + accent" for SQLite, so its search would not find them typed without
PLAIN = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "æ": "ae", "Æ": "AE", "œ": "oe",
                       "Œ": "OE", "å": "aa", "Å": "Aa"})


class Streets(osmium.SimpleHandler):
    """Street names given by associatedStreet relations: member house -> name."""

    def __init__(self):
        super().__init__()
        self.names = {}

    def relation(self, r):
        name = r.tags.get("name") or r.tags.get("addr:street")
        if r.tags.get("type") == "associatedStreet" and name:
            for m in r.members:
                if m.type in "nw" and m.role in ("house", "address", ""):
                    self.names[(m.type, m.ref)] = name.strip()


class Collect(osmium.SimpleHandler):
    def __init__(self, streets=None):
        super().__init__()
        self.streets = streets or {}
        self.other = defaultdict(set)    # place name -> its names in other languages
        self.places = []                 # (name, kind, lat, lon)
        self.houses = []                 # (street, city, plz, number, lat, lon)
        self.roads = []                  # (name, lat, lon)

    def house(self, tags, lat, lon, key=None):
        num = tags.get("addr:housenumber")
        street = tags.get("addr:street") or self.streets.get(key) or tags.get("addr:place")
        if num and street:
            num = num.replace(";", ",").replace(":", " ").strip()
            self.houses.append((street.strip(), (tags.get("addr:city") or "").strip(),
                                (tags.get("addr:postcode") or "").strip(), num, lat, lon))

    def node(self, n):
        if not n.location.valid():
            return
        kind = n.tags.get("place")
        if kind in PLACE_KINDS and n.tags.get("name"):
            name = n.tags.get("name")
            self.places.append((name, kind, n.location.lat, n.location.lon))
            self.other[name].update(v for v in map(n.tags.get, OTHER_NAMES) if v and v != name)
        if "addr:housenumber" in n.tags:
            self.house(n.tags, n.location.lat, n.location.lon, ("n", n.id))

    def way(self, w):
        road = w.tags.get("highway") in ROADS and w.tags.get("name")
        if not road and "addr:housenumber" not in w.tags:
            return
        pts = [(p.lat, p.lon) for p in w.nodes if p.location.valid()]
        if not pts:
            return
        if road:
            mid = pts[len(pts) // 2]
            self.roads.append((w.tags.get("name").strip(), mid[0], mid[1]))
        if "addr:housenumber" in w.tags:
            self.house(w.tags, sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts),
                       ("w", w.id))


class Nearest:
    """Nearest village/town/city of a point (grid search); hamlets and suburbs only when nothing else is near."""

    def __init__(self, places):
        self.big = self.grid([p for p in places if p[1] in ("city", "town", "village")])
        self.all = self.grid(places)

    @staticmethod
    def grid(places):
        g = defaultdict(list)
        for p in places:
            g[(int(p[2] * 10), int(p[3] * 10))].append(p)
        return g

    def find(self, lat, lon):
        for g in (self.big, self.all):
            a, b = int(lat * 10), int(lon * 10)
            best, bd = "", 1e9
            for i in range(a - 1, a + 2):
                for j in range(b - 1, b + 2):
                    for name, _, y, x in g.get((i, j), ()):
                        d = math.hypot(y - lat, (x - lon) * 0.63)
                        if d < bd:
                            best, bd = name, d
            if best:
                return best
        return ""


def fold(s):
    return s.replace("ß", "ss").replace("ẞ", "SS")


def words(name, city, plz, other):
    """The search words of an entry: as written, then what is new in the other spellings."""
    text = fold(" ".join((name, city, plz)))
    have = set(text.split())
    more = [w for w in " ".join([text.translate(PLAIN), *(fold(o) for o in sorted(other))]).split() if w not in have]
    return " ".join([text, *dict.fromkeys(more)])


def build(data, out):
    near = Nearest(data.places)
    groups = defaultdict(list)           # (street, city, plz) -> [(number, lat, lon)]
    for street, city, plz, num, lat, lon in data.houses:
        groups[(street, city or near.find(lat, lon), plz)].append((num, lat, lon))

    have = defaultdict(list)             # (street, city) -> points of the groups
    for (street, city, _), v in groups.items():
        have[(street, city)].append((v[0][1], v[0][2]))
    # streets without any house number (industrial estates, new roads): one entry per place
    bare = {}
    for name, lat, lon in data.roads:
        city = near.find(lat, lon)
        if (name, city) not in have:
            bare.setdefault((name, city), (lat, lon))

    if os.path.exists(out):
        os.remove(out)
    db = sqlite3.connect(out)
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA page_size=4096")
    db.execute("CREATE TABLE streets(id INTEGER PRIMARY KEY, name TEXT, city TEXT, plz TEXT, lat REAL, lon REAL, nums BLOB)")
    db.execute("CREATE VIRTUAL TABLE streets_fts USING fts4(content=\"\", t, tokenize=unicode61)")
    db.execute("CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT)")
    nid = 0

    def add(name, city, plz, lat, lon, nums):
        nonlocal nid
        nid += 1
        db.execute("INSERT INTO streets VALUES(?,?,?,?,?,?,?)",
                   (nid, name, city, plz, round(lat, 5), round(lon, 5), nums))
        db.execute("INSERT INTO streets_fts(docid, t) VALUES(?,?)", (nid, words(name, city, plz, data.other.get(city, ()))))

    for (street, city, plz), v in sorted(groups.items()):
        v.sort()
        lat = round(sum(x[1] for x in v) / len(v), 5)
        lon = round(sum(x[2] for x in v) / len(v), 5)
        text = ";".join(f"{n}:{round((a - lat) * 1e5)}:{round((o - lon) * 1e5)}" for n, a, o in v)
        add(street, city, plz, lat, lon, zlib.compress(text.encode("utf-8"), 9))
    for (name, city), (lat, lon) in sorted(bare.items()):
        add(name, city, "", lat, lon, None)
    for name, kind, lat, lon in sorted(data.places):
        add("", name, "", lat, lon, None)

    db.executemany("INSERT INTO meta VALUES(?,?)", [
        ("built", datetime.date.today().isoformat()), ("houses", str(len(data.houses))),
        ("streets", str(len(groups) + len(bare))), ("places", str(len(data.places))),
        ("data", "OpenStreetMap contributors, ODbL 1.0")])
    db.execute("INSERT INTO streets_fts(streets_fts) VALUES('optimize')")
    db.commit()
    db.execute("VACUUM")
    db.close()
    print("houses", len(data.houses), "streets", len(groups) + len(bare), "places", len(data.places),
          "db MB", os.path.getsize(out) // 1048576)


def main(src, out):
    streets = Streets()
    streets.apply_file(src)
    data = Collect(streets.names)
    data.apply_file(src, locations=True)
    build(data, out)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
