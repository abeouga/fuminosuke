from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from alembic import command
from alembic.config import Config
from app.db.models import ProcessingJob
from tests.integration.test_structured_document_list import (
    _confirm,
    _listed,
    _revision,
    _template,
)


def _columns(client: TestClient) -> dict[str, tuple[str | None, str | None]]:
    with client.app.state.database.session() as session:
        rows = session.execute(
            select(
                ProcessingJob.id,
                ProcessingJob.listing_template_id,
                ProcessingJob.listing_search_text,
            )
        ).all()
    return {job_id: (template_id, text) for job_id, template_id, text in rows}


def test_the_migration_fills_the_columns_of_documents_confirmed_before_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    template_id, version_id = _template(client, "台帳")
    confirmed = _confirm(client, version_id, "Ａ号の書類", "Xy-7", seed=81)
    reopened = _confirm(client, version_id, "再編集中", "Xy-8", seed=82)
    client.post(f"/api/v1/ocr-jobs/{reopened}/reopen",
                json={"baseRevision": _revision(client, reopened)})
    columns = _columns(client)
    listed = _listed(client, limit=1000)
    assert columns[confirmed] == (template_id, "a号の書類\nxy-7")
    assert columns[reopened] == (None, None)
    assert [item["jobId"] for item in listed] == [confirmed]

    client.app.state.database.dispose()
    path = tmp_path / "data" / "app.db"
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path.as_posix()}")
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "data" / "logs" / "app.log"))
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    command.stamp(config, "head")

    command.downgrade(config, "foreign_keys_without_on_delete")

    engine = create_engine(f"sqlite:///{path.as_posix()}")
    with engine.connect() as connection:
        names = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(processing_jobs)")}
        assert not {"listing_template_id", "listing_search_text"} & names
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").first() is None
    engine.dispose()

    command.upgrade(config, "head")

    assert _columns(client) == columns
    assert _listed(client, limit=1000) == listed
