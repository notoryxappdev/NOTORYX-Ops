import pytest

from notoryx_ops import godark


@pytest.fixture(autouse=True)
def station_starts_live():
    """Go dark is one switch per process, so no test may leave it on for the next."""
    godark._set(False)
    yield
    godark._set(False)
