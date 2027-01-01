#!/usr/bin/env python3
"""Builds lkw.db: all truck-relevant OSM data of Germany for offline use in the app.

Input: osmium geojsonseq export (with -a type,id). Output: lkw.db.gz + lkw-version.txt.
Each row holds one element in Overpass JSON form (tags reduced to what the app reads,
way geometry simplified), so the app's normal readers can use it unchanged.
Table trk points (id = rowid in el) to the roads with limits that count only for trucks (maxweight:hgv, hgv=destination, ...):
the routing engine does not know them, so the app checks every route against this small table.
"""
import datetime, gzip, json, math, os, shutil, sqlite3, sys

src, out = sys.argv[1], sys.argv[2]
KEEP = {"maxheight", "maxweight", "maxweightrating", "maxaxleload", "maxwidth", "maxlength", "hgv", "highway",
        "barrier", "tunnel", "name", "ref", "amenity", "capacity:hgv", "fuel:HGV_diesel", "hgv:fuel", "brand", "operator"}
LIMITS = ("maxheight", "maxweight", "maxweightrating", "maxaxleload", "maxwidth", "maxlength")
TRUCK_KEYS = {k + s for k in LIMITS for s in (":hgv", ":conditional", ":hgv:conditional")} | {"hgv:conditional"}
KEEP |= TRUCK_KEYS
NO_LIMIT = {"yes", "designated", "permissive", "official"}
# roads a truck can use; the signs of foot paths and farm tracks only make the file bigger
ROADS = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street", "service", "road",
         "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link", "busway"}
SIGN_KEYS = ("maxheight", "maxweight", "maxweightrating", "maxaxleload", "maxwidth", "maxlength")
TUNNEL_HW = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential"}


def truck_only(t, gtype):
    """A road with a limit the routing engine does not read."""
    if gtype != "LineString" or t.get("highway") not in ROADS:
        return False
    return bool(t.get("maxweightrating") or any(k in t for k in TRUCK_KEYS)
                or t.get("hgv") and t["hgv"] != "no" and not set(t["hgv"].replace(" ", "").split(";")) & NO_LIMIT)


def wanted(t, gtype):
    if truck_only(t, gtype):
        return True
    if t.get("maxheight"):
        return True
    if gtype != "Point" and any(t.get(k) for k in SIGN_KEYS[1:]):
        return True
    if gtype != "Point" and t.get("hgv") == "no" and t.get("highway"):
        return True
    if gtype == "Point" and t.get("barrier") == "height_restrictor":
        return True
    if gtype != "Point" and t.get("tunnel") == "yes" and t.get("highway") in TUNNEL_HW:
        return True
    a = t.get("amenity")
    if a == "fuel":
        return True
    if a == "parking" and (t.get("hgv") in ("yes", "designated") or t.get("capacity:hgv")):
        return True
    if t.get("highway") in ("rest_area", "services"):
        return True
    return False


def simplify(pts, tol):
    """Douglas-Peucker in metres (pts as [lat, lon])."""
    if len(pts) <= 2:
        return pts
    k = math.cos(math.radians(pts[0][0])) * 111320.0

    def d(p, a, b):
        ax, ay = a[1] * k, a[0] * 111320.0
        bx, by = b[1] * k, b[0] * 111320.0
        px, py = p[1] * k, p[0] * 111320.0
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
        return math.hypot(px - ax - t * dx, py - ay - t * dy)

    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        best, bi = 0, -1
        for m in range(i + 1, j):
            dd = d(pts[m], pts[i], pts[j])
            if dd > best:
                best, bi = dd, m
        if best > tol:
            keep[bi] = True
            stack += [(i, bi), (bi, j)]
    return [p for p, kk in zip(pts, keep) if kk]


def coords(g):
    t, c = g["type"], g["coordinates"]
    if t == "LineString":
        return [[x[1], x[0]] for x in c]
    if t == "Polygon":
        return [[x[1], x[0]] for x in c[0]]
    if t == "MultiPolygon":
        return [[x[1], x[0]] for x in c[0][0]]
    if t == "MultiLineString":
        return [[x[1], x[0]] for x in c[0]]
    return []


db_path = out.replace(".gz", "")
if os.path.exists(db_path):
    os.remove(db_path)
db = sqlite3.connect(db_path)
db.execute("PRAGMA journal_mode=OFF")
db.execute("PRAGMA synchronous=OFF")
db.execute("CREATE TABLE el(lat REAL, lon REAL, j TEXT)")
db.execute("CREATE TABLE trk(lat REAL, lon REAL, id INTEGER)")
db.execute("CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT)")
rows, trk, n = [], [], 0
with open(src, encoding="utf-8") as f:
    for line in f:
        line = line.strip().lstrip("\x1e")
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        p = o.get("properties") or {}
        g = o.get("geometry") or {}
        gtype = g.get("type")
        if not gtype:
            continue
        osm_type = p.get("@type") or p.get("type") or "node"
        osm_id = p.get("@id") or p.get("id") or 0
        tags = {k: v for k, v in p.items() if k in KEEP}
        if not wanted(tags, gtype):
            continue
        el = {"type": "node" if gtype == "Point" else "way", "id": int(osm_id), "tags": tags}
        if gtype == "Point":
            lat, lon = g["coordinates"][1], g["coordinates"][0]
            el["lat"], el["lon"] = round(lat, 6), round(lon, 6)
        else:
            pts = coords(g)
            if not pts:
                continue
            lat = sum(x[0] for x in pts) / len(pts)
            lon = sum(x[1] for x in pts) / len(pts)
            el["center"] = {"lat": round(lat, 6), "lon": round(lon, 6)}
            if gtype in ("LineString", "MultiLineString"):
                pts = simplify(pts, 3.0)
                el["geometry"] = [{"lat": round(x[0], 6), "lon": round(x[1], 6)} for x in pts]
                mid = pts[len(pts) // 2]
                lat, lon = mid
        if osm_type == "relation":
            el["type"] = "relation"
        rows.append((lat, lon, json.dumps(el, separators=(",", ":"), ensure_ascii=False)))
        n += 1
        if truck_only(tags, gtype):
            trk.append((lat, lon, n))   # rows get the rowids 1, 2, 3 ...
        if len(rows) >= 50000:
            db.executemany("INSERT INTO el VALUES(?,?,?)", rows)
            rows = []
db.executemany("INSERT INTO el VALUES(?,?,?)", rows)
db.execute("CREATE INDEX el_pos ON el(lat, lon)")
version = datetime.date.today().isoformat()
db.executemany("INSERT INTO meta VALUES(?,?)", [("version", version), ("count", str(n)),
                                                ("source", "OpenStreetMap contributors (ODbL), Geofabrik Germany")])
db.commit()
db.execute("VACUUM")
# after VACUUM, which may give new rowids
db.executemany("INSERT INTO trk VALUES(?,?,?)", trk)
db.execute("CREATE INDEX trk_pos ON trk(lat, lon)")
db.commit()
bad = sum(not truck_only(json.loads(j)["tags"], "LineString") for (j,) in db.execute("SELECT j FROM trk JOIN el ON el.rowid = trk.id"))
assert bad == 0 and db.execute("SELECT count(*) FROM trk JOIN el ON el.rowid = trk.id AND el.lat = trk.lat").fetchone()[0] == len(trk)
db.close()
with open(db_path, "rb") as fi, gzip.open(out, "wb", 9) as fo:
    shutil.copyfileobj(fi, fo)
with open(os.path.join(os.path.dirname(os.path.abspath(out)), "lkw-version.txt"), "w") as v:
    v.write(version)
print("elements", n, "truck-only", len(trk), "db", os.path.getsize(db_path), "gz", os.path.getsize(out))
