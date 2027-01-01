#!/usr/bin/env bash
# Print the version a minimal checkout builds as: project(VERSION) plus
# MINIMAL_VERSION_SUFFIX (e.g. "b" for a beta), from its CMakeLists.txt.
# Usage: scripts/minimal_version.sh <path-to-minimal>
set -euo pipefail
cmake="${1:?usage: minimal_version.sh <path-to-minimal>}/CMakeLists.txt"
version=$(sed -n '/^project(minimal/,/)/s/^[[:space:]]*VERSION[[:space:]]*\([0-9.]*\).*/\1/p' "$cmake" | head -1)
suffix=$(sed -n 's/^set(MINIMAL_VERSION_SUFFIX[[:space:]]*"\([^"]*\)").*/\1/p' "$cmake" | head -1)
test -n "$version" || { echo "minimal_version: no project(VERSION) in $cmake" >&2; exit 1; }
echo "$version$suffix"
