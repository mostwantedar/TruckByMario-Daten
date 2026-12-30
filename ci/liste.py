#!/usr/bin/env python3
"""Writes the list of files the app reads (karten.json, adressen.json, kacheln.json).

usage: liste.py <new list> <file suffix> <folder with the files, or with one .json entry per file> [key=value ...]
"""
import datetime
import hashlib
import json
import os
import re
import sys


def entries(folder, suffix):
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if name.endswith(suffix):
            with open(path, "rb") as f:
                sha = hashlib.file_digest(f, "sha256").hexdigest()
            yield {"id": name[:-len(suffix)], "file": name, "bytes": os.path.getsize(path), "sha256": sha,
                   "date": datetime.date.today().isoformat()}
        elif name.endswith(".json"):
            with open(path) as f:
                yield json.load(f)


def main(out, suffix, folder, *extra):
    states = sorted(entries(folder, suffix), key=lambda e: e["id"])
    if not states:
        sys.exit("no files")
    for e in states:
        # the app takes no other names; GitHub takes release files below 2 GiB
        if not re.fullmatch(r"[a-z-]+\.(tar\.xz|db\.xz|map)", e["file"]) or not 0 < e["bytes"] < 2 ** 31:
            sys.exit(f"not usable: {e}")
    res = {"date": max(e["date"] for e in states), "data": "OpenStreetMap contributors, ODbL 1.0",
           **dict(x.split("=", 1) for x in extra), "states": states}
    with open(out, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1))
    print(len(states), "regions,", sum(e["bytes"] for e in states), "bytes")


if __name__ == "__main__":
    main(*sys.argv[1:])
