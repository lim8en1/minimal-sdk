#!/usr/bin/env bash
# Copy minimal's protos from a minimal checkout and record the revision they came from.
# Usage: scripts/sync_proto.sh <path-to-minimal>
set -euo pipefail
src="${1:?usage: sync_proto.sh <path-to-minimal>}"
here="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$here/proto/minimal/v1"
cp "$src"/proto/minimal/v1/*.proto "$here/proto/minimal/v1/"
rev="$(git -C "$src" rev-parse HEAD 2>/dev/null || echo unknown)"
dirty="$(git -C "$src" status --porcelain -- proto 2>/dev/null | head -1)"
echo "${rev}${dirty:+-dirty}" > "$here/minimal_sdk/_proto/SOURCE"
"$here/scripts/gen_proto.sh"
