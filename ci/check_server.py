"""Checks a download address before server.txt points the app to it.

Every file of the releases the app uses is downloaded from the address and compared with the checksum GitHub keeps
for it. A broken download must go on in the middle (the app does that with the large maps).

usage: check_server.py https://address/   (GH_REPO and GH_TOKEN in the environment)
"""
import hashlib
import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

RELEASES = ("offline-karten", "offline-adressen", "offline-kacheln", "lkw-daten", "firmen-db")
AGENT = {"User-Agent": "GoTruck"}


def get(url, headers=None):
    return urllib.request.urlopen(urllib.request.Request(url, headers={**AGENT, **(headers or {})}), timeout=120)


def assets(tag):
    head = {"Authorization": "Bearer " + os.environ["GH_TOKEN"]}
    url = f"https://api.github.com/repos/{os.environ['GH_REPO']}/releases/tags/{tag}"
    return [(tag, a["name"], a["size"], a["digest"]) for a in json.load(get(url, head))["assets"]]


def check(base, tag, name, size, digest):
    """Text of the problem, or None."""
    url = f"{base}{tag}/{name}"
    try:
        sha, n = hashlib.sha256(), 0
        with get(url) as r:
            while block := r.read(1 << 20):
                sha.update(block)
                n += len(block)
        if n != size or "sha256:" + sha.hexdigest() != digest:
            return f"{tag}/{name}: {n} of {size} bytes, or another content"
        if size > 20_000_000:
            start = size - 1_000_000
            with get(url, {"Range": f"bytes={start}-"}) as r:
                part = r.read()
                if r.status != 206 or len(part) != size - start:
                    return f"{tag}/{name}: cannot go on in the middle (HTTP {r.status}, {len(part)} bytes)"
    except OSError as e:
        return f"{tag}/{name}: {e}"
    return None


def main():
    base = sys.argv[1].strip()
    # the same rule as Packs.validServer in the app: it ignores any other address
    if not re.fullmatch(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+/([A-Za-z0-9_-][A-Za-z0-9._-]*/)*", base):
        sys.exit(f"the app does not accept this address: {base}")
    files = [f for tag in RELEASES for f in assets(tag)]
    with ThreadPoolExecutor(6) as pool:
        bad = [p for p in pool.map(lambda f: check(base, *f), files) if p]
    for p in bad:
        print("::error::" + p)
    print(f"{base}: {len(files) - len(bad)} of {len(files)} files are right, {sum(f[2] for f in files)} bytes")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
