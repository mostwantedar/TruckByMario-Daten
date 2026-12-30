#!/usr/bin/env python3
"""The regions of the offline maps: one download in the app = one region (its id names the files).

usage: regionen.py ids [id ...]            the ids as a JSON list (all, or only those given)
       regionen.py countries [id ...]      Geofabrik extracts the common build of these regions needs
       regionen.py polys <folder> [id ...] downloads the borders, one <id>.poly per region

Ids are used in file names and on the phone: only a-z and hyphens, and never renamed.
"""
import json
import os
import sys
import time
import urllib.request

AGENT = {"User-Agent": "TruckByMario-Daten (GitHub Actions, monthly)"}
SERVER = "https://download.geofabrik.de/"

GERMANY = ["baden-wuerttemberg", "bayern", "berlin", "brandenburg", "bremen", "hamburg", "hessen",
           "mecklenburg-vorpommern", "niedersachsen", "nordrhein-westfalen", "rheinland-pfalz", "saarland",
           "sachsen", "sachsen-anhalt", "schleswig-holstein", "thueringen"]
WHOLE = ["austria", "belgium", "czech-republic", "denmark", "luxembourg", "netherlands", "poland"]
# France is too large for one file: its 13 regions, put together from the smaller ones Geofabrik has
FRANCE = {
    "auvergne-rhone-alpes": ["auvergne", "rhone-alpes"],
    "bourgogne-franche-comte": ["bourgogne", "franche-comte"],
    "bretagne": ["bretagne"],
    "centre-val-de-loire": ["centre"],
    "corse": ["corse"],
    "grand-est": ["alsace", "champagne-ardenne", "lorraine"],
    "hauts-de-france": ["nord-pas-de-calais", "picardie"],
    "ile-de-france": ["ile-de-france"],
    "normandie": ["basse-normandie", "haute-normandie"],
    "nouvelle-aquitaine": ["aquitaine", "limousin", "poitou-charentes"],
    "occitanie": ["languedoc-roussillon", "midi-pyrenees"],
    "pays-de-la-loire": ["pays-de-la-loire"],
    "provence-alpes-cote-d-azur": ["provence-alpes-cote-d-azur"],
}

# id -> (extracts of the country, extracts of the region)
REGIONS = {s: (["europe/germany"], ["europe/germany/" + s]) for s in GERMANY}
REGIONS.update({c: (["europe/" + c], ["europe/" + c]) for c in WHOLE})
REGIONS["switzerland"] = (["europe/switzerland", "europe/liechtenstein"],) * 2
REGIONS.update({r: (["europe/france"], ["europe/france/" + p for p in parts]) for r, parts in FRANCE.items()})
REGIONS["provence-alpes-cote-d-azur"] = (["europe/france", "europe/monaco"],
                                         ["europe/france/provence-alpes-cote-d-azur", "europe/monaco"])


def wanted(ids):
    for i in ids:
        if i not in REGIONS:
            sys.exit("unknown region " + i)
    return sorted(ids or REGIONS)


def countries(ids):
    """All regions: the whole countries. Only a few regions: their own small extracts."""
    return sorted({e for i in wanted(ids) for e in REGIONS[i][1 if ids else 0]})


def fetch(url):
    for wait in (30, 60, 120, 240, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=60) as r:
                return r.read().decode()
        except OSError as e:
            if wait is None:
                raise
            print(url, e, "- again in", wait, "s", file=sys.stderr)
            time.sleep(wait)


def polys(folder, ids):
    os.makedirs(folder, exist_ok=True)
    for i in wanted(ids):
        rings = []
        for e in REGIONS[i][1]:
            lines = [x for x in fetch(f"{SERVER}{e}.poly").splitlines() if x.strip()]
            if lines[-1].strip() != "END" or lines[-2].strip() != "END":
                sys.exit("not a border file: " + e)
            rings += lines[1:-1]
        with open(os.path.join(folder, i + ".poly"), "w") as f:
            f.write("\n".join([i, *rings, "END"]) + "\n")
    print(len(os.listdir(folder)), "borders")


def main(what, *args):
    if what == "ids":
        print(json.dumps(wanted(args)))
    elif what == "countries":
        print("\n".join(countries(args)))
    elif what == "polys":
        polys(args[0], args[1:])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(*sys.argv[1:])
