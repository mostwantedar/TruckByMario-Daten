#!/usr/bin/env python3
"""Builds firmen.db (SQLite + FTS4) with all named companies/places in Germany.

Input: OSM GeoJSON sequence (osmium export) and optionally an Overture places GeoParquet.
Output: firmen.db.gz
Table firmen(id, name, kind, street, city, plz, lat, lon, src) + FTS4 table firmen_fts(name, city, kind).
"""
import gzip, json, math, os, shutil, sqlite3, sys

osm_path, overture_path, out = sys.argv[1], sys.argv[2], sys.argv[3]

MIN_CONF = float(os.environ.get("MIN_CONF", "0.7"))
KIND_KEYS = ["office", "shop", "industrial", "craft", "amenity", "man_made", "landuse", "building", "tourism", "highway"]

def centroid(g):
    t = g.get("type")
    c = g.get("coordinates")
    if t == "Point":
        return c[1], c[0]
    pts = []
    def walk(x):
        if isinstance(x, list) and x and isinstance(x[0], (int, float)):
            pts.append(x)
        elif isinstance(x, list):
            for y in x:
                walk(y)
    walk(c)
    if not pts:
        return None
    return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)

db_path = out.replace(".gz", "")
if os.path.exists(db_path):
    os.remove(db_path)
db = sqlite3.connect(db_path)
db.execute("PRAGMA journal_mode=OFF")
db.execute("PRAGMA synchronous=OFF")
db.execute("CREATE TABLE firmen(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, street TEXT, city TEXT, plz TEXT, lat REAL, lon REAL, src TEXT)")
seen = set()
rows = []
n_osm = n_ov = 0

def key(name, lat, lon):
    return (name.lower().strip(), round(lat, 3), round(lon, 3))

def flush():
    global rows
    db.executemany("INSERT INTO firmen(name,kind,street,city,plz,lat,lon,src) VALUES(?,?,?,?,?,?,?,?)", rows)
    rows = []

with open(osm_path, encoding="utf-8") as f:
    for line in f:
        line = line.strip().lstrip("\x1e")
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        p = o.get("properties") or {}
        name = p.get("name") or p.get("operator") or p.get("brand")
        if not name:
            continue
        ll = centroid(o.get("geometry") or {})
        if not ll:
            continue
        kind = ""
        for k in KIND_KEYS:
            if k in p:
                kind = k + "=" + str(p[k])
                break
        street = ((p.get("addr:street") or "") + " " + (p.get("addr:housenumber") or "")).strip()
        city = p.get("addr:city") or p.get("addr:place") or ""
        plz = p.get("addr:postcode") or ""
        k = key(name, *ll)
        if k in seen:
            continue
        seen.add(k)
        rows.append((name, kind, street, city, plz, round(ll[0], 6), round(ll[1], 6), "osm"))
        n_osm += 1
        if len(rows) >= 50000:
            flush()
flush()

if overture_path and os.path.exists(overture_path):
    import pyarrow.parquet as pq
    pf = pq.ParquetFile(overture_path)
    for batch in pf.iter_batches(batch_size=100000, columns=["names", "categories", "addresses", "bbox", "confidence"]):
        for r in batch.to_pylist():
            names = r.get("names") or {}
            name = names.get("primary")
            if not name:
                continue
            bb = r.get("bbox") or {}
            try:
                lat = (bb["ymin"] + bb["ymax"]) / 2
                lon = (bb["xmin"] + bb["xmax"]) / 2
            except Exception:
                continue
            addrs = r.get("addresses") or []
            a = addrs[0] if addrs else {}
            if not a or a.get("country") != "DE":
                continue
            if (r.get("confidence") or 0) < MIN_CONF:
                continue
            k = key(name, lat, lon)
            if k in seen:
                continue
            seen.add(k)
            cat = (r.get("categories") or {}).get("primary") or ""
            street = a.get("freeform") or ""
            rows.append((name, "ov=" + cat, street, a.get("locality") or "", a.get("postcode") or "", round(lat, 6), round(lon, 6), "overture"))
            n_ov += 1
            if len(rows) >= 50000:
                flush()
    flush()

db.execute("CREATE VIRTUAL TABLE firmen_fts USING fts4(name, city, tokenize=unicode61)")
db.execute("INSERT INTO firmen_fts(docid, name, city) SELECT id, name, city FROM firmen")
db.execute("INSERT INTO firmen_fts(firmen_fts) VALUES('optimize')")
db.execute("CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT)")
import datetime
db.executemany("INSERT INTO meta VALUES(?,?)", [("built", datetime.date.today().isoformat()), ("osm", str(n_osm)), ("overture", str(n_ov))])
db.commit()
db.execute("VACUUM")
db.close()
with open(db_path, "rb") as fi, gzip.open(out, "wb", compresslevel=6) as fo:
    shutil.copyfileobj(fi, fo, 1 << 20)
print("osm", n_osm, "overture", n_ov, "db MB", os.path.getsize(db_path) // 1048576, "gz MB", os.path.getsize(out) // 1048576)
