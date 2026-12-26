import pytest


@pytest.fixture
def anyio_backend():
    """The async tests are run by the plugin of anyio, that httpx needs."""
    return "asyncio"
