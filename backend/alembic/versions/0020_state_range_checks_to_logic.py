"""The allowed states and number ranges are kept by the business logic, not CHECK constraints.

Every CHECK constraint of the tables below is removed; paged_ocr_budgets keeps its own.

SQLite cannot drop a constraint, and rebuilding a table would run the ON DELETE actions of the
rows that reference it. Removing a CHECK does not change how SQLite stores the rows, so the
table's CREATE statement is edited in place, as https://www.sqlite.org/lang_altertable.html
("Making Other Kinds Of Table Schema Changes") describes.

Downgrade leaves the constraints off: the earlier code writes only values they allow.
"""

import re

import sqlalchemy as sa

from alembic import op

revision = "state_range_checks_to_logic"
down_revision = "chat_conversations_v1"
branch_labels = None
depends_on = None

TABLES = (
    "template_versions",
    "api_call_ledger",
    "assistant_sessions",
    "editing_sessions",
    "paged_ocr_calls",
    "document_series_links",
    "resource_operations",
    "mutation_requests",
    "assistant_proposals",
    "editing_turns",
    "editing_command_requests",
    "editing_voice_streams",
    "editing_voice_audio_items",
)

# One CHECK clause (its expression nests at most one group, as in "state IN ('A','B')"),
# with the comma before a table constraint or the space before a column constraint.
_CHECK = re.compile(
    r"\s*,?\s*(?:CONSTRAINT\s+\S+\s+)?CHECK\s*\((?:[^()']|'[^']*'|\((?:[^()']|'[^']*')*\))*\)",
    re.IGNORECASE,
)


def _drop_sqlite() -> None:
    bind = op.get_bind()
    edited = {}
    for table in TABLES:
        sql = bind.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).scalar()
        if sql is None:
            continue
        without = _CHECK.sub("", sql)
        if re.search(r"\bCHECK\b", without, re.IGNORECASE):
            raise RuntimeError(f"Unrecognized CHECK constraint on {table}")
        if without != sql:
            edited[table] = without
    if not edited:
        return
    version = bind.exec_driver_sql("PRAGMA schema_version").scalar()
    bind.exec_driver_sql("PRAGMA writable_schema=ON")
    try:
        for table, sql in edited.items():
            bind.exec_driver_sql(
                "UPDATE sqlite_master SET sql=? WHERE type='table' AND name=?", (sql, table)
            )
        # A new schema version makes every connection read the edited statements again.
        bind.exec_driver_sql(f"PRAGMA schema_version={int(version) + 1}")
    finally:
        bind.exec_driver_sql("PRAGMA writable_schema=OFF")
    if bind.exec_driver_sql("PRAGMA quick_check").scalar() != "ok":
        raise RuntimeError("The edited SQLite schema failed its check")


def _drop_postgresql() -> None:
    bind = op.get_bind()
    for table in TABLES:
        names = bind.execute(
            sa.text(
                "SELECT conname FROM pg_constraint "
                "WHERE conrelid = to_regclass(:table) AND contype = 'c'"
            ),
            {"table": table},
        ).scalars().all()
        for name in names:
            op.drop_constraint(name, table, type_="check")


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _drop_postgresql()
    else:
        _drop_sqlite()


def downgrade() -> None:
    pass
