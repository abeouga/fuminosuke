"""POST /api/v2/structured/documents/batch: several documents read in one call."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.base import Base
from app.db.session import Database
from app.main import create_app
from tests.integration.test_data_integrity_rules import _active_version, _confirmed, _read

BATCH = "/api/v2/structured/documents/batch"


@pytest.fixture
def structured(settings_factory: Callable[..., Settings]) -> Iterator[TestClient]:
    settings = settings_factory(structured_data_enabled=True)
    database = Database(settings.database)
    Base.metadata.create_all(database.engine)
    database.dispose()
    with TestClient(create_app(settings), base_url="http://localhost") as test_client:
        yield test_client


def test_documents_read_together_are_as_each_is_read_alone(structured: TestClient) -> None:
    _, ledger = _active_version(structured, "台帳")
    first = _confirmed(structured, ledger, seed=51)
    second = _confirmed(structured, ledger, seed=52)
    not_confirmed = _read(structured, ledger, seed=55).json()["jobId"]

    response = structured.post(
        BATCH, json={"jobIds": [second, "missing", not_confirmed, first, second]}
    )

    assert response.status_code == 200, response.text
    alone = [structured.get(f"/api/v2/structured/documents/{i}") for i in (second, first)]
    assert all(r.status_code == 200 for r in alone)
    # In the asked order, once each; the ones GET refuses (missing, not confirmed) left out.
    assert response.json()["items"] == [r.json() for r in alone]


@pytest.mark.parametrize("count", [0, 201])
def test_the_number_of_documents_is_limited(structured: TestClient, count: int) -> None:
    response = structured.post(BATCH, json={"jobIds": [f"job-{n}" for n in range(count)]})

    assert response.status_code == 422
