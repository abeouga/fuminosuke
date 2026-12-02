from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from app.assistant.models import AssistantProposal, AssistantSession


def test_check_removal_keeps_rows_that_reference_the_edited_tables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "migration.db"
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path.as_posix()}")
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "app.log"))
    config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
    command.upgrade(config, "chat_conversations_v1")
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    now = datetime.now(UTC)
    with Session(engine) as session:
        owner = AssistantSession(token_hash="a" * 64, context_json={}, expires_at=now)
        session.add(owner)
        session.flush()
        # ON DELETE CASCADE: rebuilding assistant_sessions would have deleted this row.
        session.add(
            AssistantProposal(
                session_id=owner.id, context_revision=1, context_json={}, plan_json={},
                diff_hash="b" * 64, expires_at=now,
            )
        )
        session.commit()

    command.upgrade(config, "state_range_checks_to_logic")

    tables = ScriptDirectory.from_config(config).get_revision(
        "state_range_checks_to_logic"
    ).module.TABLES
    with engine.begin() as connection:
        for table in tables:
            sql = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:name"),
                {"name": table},
            ).scalar_one()
            assert "CHECK" not in sql.upper(), table
        assert connection.scalar(text("SELECT COUNT(*) FROM assistant_proposals")) == 1
        # The connection reads the edited schema: a value the old CHECK refused is stored.
        connection.execute(text("UPDATE assistant_sessions SET context_revision = 0"))
        assert connection.scalar(text("PRAGMA foreign_key_check")) is None
    engine.dispose()
