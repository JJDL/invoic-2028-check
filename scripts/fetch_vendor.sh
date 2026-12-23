#!/usr/bin/env bash
# Fetch the third-party sources of LICENSES.md at their pinned commits.
# Usage: scripts/fetch_vendor.sh [TARGET_DIR]   (default: vendor/ in this repository)
# Safe to run again: a source that is already right is left alone. Any doubt is an error.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
target=${1:-$root/vendor}

SOURCES="
en16931              ConnectingEurope/eInvoicing-EN16931  07682d7185214989c903923664ae5cf233b4cf31
xrechnung-testsuite  itplr-kosit/xrechnung-testsuite      1ce1dafffd035e5ce59a7ab0d3bf44ac14af16c9
xrechnung-schematron itplr-kosit/xrechnung-schematron     7e3ddbe224674427fd174a8406635708b0d50ed1
edifact-mapping      php-edifact/edifact-mapping          c875cda084bcfa6d885652756077464c12d78c72
"

die() { echo "fetch_vendor: ERROR: $*" >&2; exit 1; }

head_of() { git -C "$1" rev-parse --verify --quiet HEAD || true; }

fetch() {
    local dir=$target/$1 url=https://github.com/$2.git sha=$3 state=present changes
    # Without its own .git, "git -C" would silently act on a surrounding repository.
    if [ ! -d "$dir/.git" ]; then
        [ -z "$(ls -A "$dir" 2>/dev/null)" ] || die "$dir exists but is not a git checkout"
        git init --quiet "$dir" || die "cannot create $dir"
    fi
    if [ "$(head_of "$dir")" != "$sha" ]; then
        git -C "$dir" fetch --quiet --depth 1 "$url" "$sha" || die "cannot fetch $sha from $url"
        git -C "$dir" checkout --quiet --detach "$sha" || die "cannot check out $sha in $dir"
        state=fetched
    fi
    [ "$(head_of "$dir")" = "$sha" ] || die "$dir is not at $sha"
    changes=$(git -C "$dir" status --porcelain) || die "cannot read the state of $dir"
    [ -z "$changes" ] || die "$dir has local changes; the sources must stay unmodified"
    echo "$state  $1  $sha"
}

mkdir -p "$target"
while read -r name repo sha; do
    [ -z "$name" ] || fetch "$name" "$repo" "$sha" </dev/null
done <<<"$SOURCES"
echo "fetch_vendor: all sources verified in $target"
