#!/usr/bin/env bash
# Regenerate minimal_sdk/_proto from proto/ (every .proto there). Needs
# grpcio-tools (uv sync). Generates into a temp dir and swaps the result in
# only once it imports, so a failure leaves the committed code untouched.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
out="$here/minimal_sdk/_proto"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$here"
protos=(proto/minimal/v1/*.proto)
uv run --no-sync python -m grpc_tools.protoc -I proto \
  --python_out="$work" --pyi_out="$work" --grpc_python_out="$work" "${protos[@]}"
# protoc emits absolute imports rooted at the proto path ("from minimal.v1 import ...");
# re-root them under the package so the generated code needs no sys.path tweaks.
find "$work/minimal" \( -name '*.py' -o -name '*.pyi' \) -print0 |
  while IFS= read -r -d '' f; do
    sed -i.bak 's/^from minimal\.v1 import/from minimal_sdk._proto.minimal.v1 import/' "$f"
    rm "$f.bak"
  done
touch "$work/minimal/__init__.py" "$work/minimal/v1/__init__.py"
rm -rf "$out/minimal.new" "$out/minimal.old"
mv "$work/minimal" "$out/minimal.new"
[ -d "$out/minimal" ] && mv "$out/minimal" "$out/minimal.old"
mv "$out/minimal.new" "$out/minimal"
if ! uv run --no-sync python -c "
import importlib
for p in '''${protos[*]}'''.split():
    stem = p.rsplit('/', 1)[1].removesuffix('.proto')
    importlib.import_module('minimal_sdk._proto.minimal.v1.' + stem + '_pb2')
"; then
  echo "gen_proto: the generated code does not import; restoring the previous code" >&2
  rm -rf "$out/minimal"
  [ -d "$out/minimal.old" ] && mv "$out/minimal.old" "$out/minimal"
  exit 1
fi
rm -rf "$out/minimal.old"
