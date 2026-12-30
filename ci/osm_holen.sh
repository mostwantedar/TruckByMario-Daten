#!/bin/bash
# Downloads the Geofabrik extracts of the wanted regions and joins them into one file without duplicates, so that roads
# and drawn map go on across the borders.  usage: osm_holen.sh <out.osm.pbf> <osmium tags-filter terms, or ""> [region ...]
set -euo pipefail
out=$1 filter=$2
shift 2
dir=$(mktemp -d -p "$(dirname "$out")")
files=()
for e in $(python3 "$(dirname "$0")/regionen.py" countries "$@"); do
  f=$dir/$(basename "$e").osm.pbf
  curl -sSfL --retry 8 --retry-delay 60 --retry-all-errors -A "TruckByMario-Daten (GitHub Actions, monthly)" -o "$f" "https://download.geofabrik.de/$e-latest.osm.pbf"
  ls -l "$f"
  if [ -n "$filter" ]; then
    # shellcheck disable=SC2086
    osmium tags-filter "$f" $filter -o "$dir/f.osm.pbf" --no-progress
    mv "$dir/f.osm.pbf" "$f"
  fi
  files+=("$f")
done
osmium merge "${files[@]}" -o "$dir/all.pbf" -f pbf --no-progress
rm "${files[@]:?}"
# extracts of different days can hold two versions of an object at the border: only the newest stays
osmium time-filter "$dir/all.pbf" -f pbf -o "$out" --overwrite --no-progress
rm "${dir:?}/all.pbf"
rmdir "${dir:?}"
ls -l "$out"
