from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from minimal_sdk import Options

from .harness import Arena, FakeProvider

BUILD = os.environ.get("MINIMAL_BUILD")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "integration" in str(item.fspath):
            item.add_marker(pytest.mark.integration)
            if not BUILD:
                item.add_marker(pytest.mark.skip(
                    reason="set MINIMAL_BUILD to a built minimal tree (e.g. <minimal>/build)"))


@pytest.fixture(scope="module")
def provider() -> Iterator[FakeProvider]:
    fake = FakeProvider()
    yield fake
    fake.close()


@pytest.fixture
def arena(provider: FakeProvider) -> Iterator[Arena]:
    assert BUILD
    provider.script.clear()
    provider.requests.clear()
    instance = Arena(Path(BUILD).resolve(), provider)
    try:
        yield instance
    finally:
        output = instance.stop()
        instance.close()
        if os.environ.get("MINIMAL_SDK_SHOW_SERVER_LOG"):
            print(output)


@pytest.fixture
def live(arena: Arena) -> Options:
    arena.start()
    return Options(server=str(arena.socket), autospawn=False, cwd=arena.project)
