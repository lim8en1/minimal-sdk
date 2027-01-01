#!/usr/bin/env bash
# Copy minimal's protos from a minimal checkout, regenerate the Python code, and
# record the revision and version they came from (only once generation has
# succeeded). The SDK's own version follows minimal's: see README, Versioning.
# Usage: scripts/sync_proto.sh <path-to-minimal>
set -euo pipefail
src="${1:?usage: sync_proto.sh <path-to-minimal>}"
here="$(cd "$(dirname "$0")/.." && pwd)"
if ! rev="$(git -C "$src" rev-parse HEAD 2>/dev/null)"; then
  echo "sync_proto: $src is not a git checkout; its revision cannot be recorded" >&2
  exit 1
fi
# Any local change under proto/ makes the recorded revision approximate.
if [ -n "$(git -C "$src" status --porcelain -- proto)" ]; then rev="$rev-dirty"; fi
# Replace, not overlay: a proto deleted upstream must not linger here.
rm -rf "$here/proto/minimal/v1"
mkdir -p "$here/proto/minimal/v1"
cp "$src"/proto/minimal/v1/*.proto "$here/proto/minimal/v1/"
version="$("$here/scripts/minimal_version.sh" "$src")"
"$here/scripts/gen_proto.sh"
echo "$rev" > "$here/minimal_sdk/_proto/SOURCE"
echo "$version" > "$here/minimal_sdk/_proto/MINIMAL_VERSION"
echo "sync_proto: minimal $version at $rev; keep minimal_sdk.__version__ in step"
