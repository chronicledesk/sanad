#!/bin/sh
# Build the module archive from the tracked tree, so the tarball has exactly one entry per
# file: no working directories, no gathered sources, no duplicate hardlink entries.
#   ./pack_module.sh [outfile]
set -e
cd "$(dirname "$0")"
out="${1:-/downloads/sanad-engine-module-$(date +%Y%m%d-%H%M).tar.gz}"
list=$(mktemp)
git ls-files \
  | grep -v '^out/' \
  | grep -v '^sources_' \
  | grep -v '^run1\.log$' \
  | grep -v '^assets/cand_ACLI_sports_type\.svg$' > "$list"
tar -czf "$out" -T "$list"
echo "$out"
echo "entries: $(tar -tzf "$out" | wc -l)"
echo "files on disk: $(tar -tzf "$out" | while read -r f; do [ -f "$f" ] && echo x; done | wc -l)"
rm -f "$list"
