from __future__ import annotations

from collections.abc import Iterator

import pytest

from minimal_sdk import Options

from .fake_server import FakeServer


@pytest.fixture
def fake() -> Iterator[FakeServer]:
    server = FakeServer().start()
    try:
        yield server
    finally:
        server.stop()
    if server.service.script_errors:
        # A script's own failure (an assert on what the client sent, say) is
        # the test's failure, whatever the client side saw.
        first = server.service.script_errors[0]
        raise AssertionError(f"a fake-server script raised: {first!r}") from first


@pytest.fixture
def options(fake: FakeServer, tmp_path) -> Options:
    return Options(server=fake.socket, autospawn=False, cwd=tmp_path)
