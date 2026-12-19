#!/usr/bin/env bash
# Regenerate minimal_sdk/_proto from proto/. Needs grpcio-tools (uv sync --dev).
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
out="$here/minimal_sdk/_proto"
rm -rf "$out/minimal"
cd "$here"
uv run --no-sync python -m grpc_tools.protoc -I proto \
  --python_out="$out" --pyi_out="$out" --grpc_python_out="$out" \
  proto/minimal/v1/common.proto proto/minimal/v1/session_service.proto
# protoc emits absolute imports rooted at the proto path ("from minimal.v1 import ...");
# re-root them under the package so the generated code needs no sys.path tweaks.
find "$out/minimal" -name '*.py' -o -name '*.pyi' | while read -r f; do
  sed -i.bak 's/^from minimal\.v1 import/from minimal_sdk._proto.minimal.v1 import/' "$f" && rm "$f.bak"
done
touch "$out/minimal/__init__.py" "$out/minimal/v1/__init__.py"
