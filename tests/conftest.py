import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from titan.core_bridge import open_core  # noqa: E402
from titan.events import EventBus  # noqa: E402


@pytest.fixture
def bus():
    return EventBus()


@pytest.fixture(params=["rust", "python"])
def core(request, bus):
    c = open_core(bus, prefer_rust=request.param == "rust")
    if c.name != request.param:
        pytest.skip("Rust core binary not built")
    yield c
    c.close()
