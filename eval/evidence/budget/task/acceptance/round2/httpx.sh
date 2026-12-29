#!/bin/sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
export FRESH_CASES="$here/../fresh.tsv" FRESH_ROOT="$2" HTTPX_REPORT="$3"
cd "$1"
file=crates/code/src/navigation/credentials.rs
backup=$(mktemp)
cp "$file" "$backup"
restore_guard() {
  if cmp -s "$file" "$backup.withtest"; then
    cp "$backup" "$file"
    rm "$backup" "$backup.withtest"
  else
    echo "Unexpected parallel edit, please inspect $file" >&2
    exit 1
  fi
}
cat "$backup" "$here/httpx.rs" > "$backup.withtest"
trap restore_guard EXIT
cp "$backup.withtest" "$file"
cargo test --release --locked -p memora-code --features local-model --lib httpx_boundaries -- --nocapture
