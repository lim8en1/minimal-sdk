"""The SDK's version follows minimal's (README, Versioning)."""

from __future__ import annotations

import re
from pathlib import Path

import minimal_sdk

RECORDED = Path(minimal_sdk.__file__).parent / "_proto" / "MINIMAL_VERSION"


def _numbers(version: str) -> tuple[int, ...]:
    match = re.match(r"\d+(\.\d+)*", version)
    assert match, version
    return tuple(int(part) for part in match.group(0).split("."))


def test_the_sdk_version_follows_the_vendored_minimal_version():
    minimal = RECORDED.read_text().strip()
    sdk = minimal_sdk.__version__
    if ".dev" in sdk:
        # Between releases, tracking minimal's main: ahead of the last release.
        assert _numbers(sdk) > _numbers(minimal), (sdk, minimal)
    else:
        # A release speaks exactly that minimal release's protocol.
        assert sdk == minimal, (sdk, minimal)
