import pytest

from tests.support import print_preparation as pinned  # noqa: F401
from tests.support.print_preparation import (  # noqa: F401
    prepared_fixture,
    print_template,
    saved_template,
)

# calc_fixture below takes prepared_fixture by name; pytest resolves it.


@pytest.fixture
def calc_fixture(prepared_fixture):  # noqa: F811
    # Preparation always measures the Calc print grid; the shared fixture already does.
    return prepared_fixture
