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


@pytest.fixture
def options(fake: FakeServer, tmp_path) -> Options:
    return Options(server=fake.socket, autospawn=False, cwd=tmp_path)
