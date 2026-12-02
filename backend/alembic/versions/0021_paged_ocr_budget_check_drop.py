"""Drop the CHECK on paged_ocr_budgets; PagedCallBudget.reserve keeps the call cap.

SQLite cannot drop a constraint, so the table is rebuilt from its current definition. A parent
dropped with foreign keys on deletes its children in cascade, so paged_ocr_calls is moved aside
and rebuilt from its own current definition too, and both keep their rows.
"""

import re
from collections.abc import Callable

import sqlalchemy as sa

from alembic import op

revision = "paged_ocr_budget_check_drop"
down_revision = "state_range_checks_to_logic"
branch_labels = None
depends_on = None

CHECK = "max_calls > 0 AND used_calls >= 0 AND used_calls <= max_calls"
BUDGET_COLUMNS = "job_id, snapshot_sha256, max_calls, used_calls"
CALL_COLUMNS = "job_id, call_number, page_id, attempt_number, reserved_at"


def _without_check(sql: str) -> str:
    changed, count = re.subn(r",\s*CHECK \(" + re.escape(CHECK) + r"\)", "", sql)
    if count != 1:
        raise RuntimeError("paged_ocr_budgets has no expected CHECK constraint")
    return changed


def _with_check(sql: str) -> str:
    return sql[: sql.rindex(")")].rstrip() + f",\n\tCHECK ({CHECK})\n)"


def _rebuild_sqlite(change: Callable[[str], str]) -> None:
    bind = op.get_bind()

    def table_sql(name: str) -> str:
        return bind.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).scalar_one()

    budgets_sql = change(table_sql("paged_ocr_budgets"))
    calls_sql = table_sql("paged_ocr_calls")
    bind.exec_driver_sql("ALTER TABLE paged_ocr_calls RENAME TO paged_ocr_calls_old")
    bind.exec_driver_sql("ALTER TABLE paged_ocr_budgets RENAME TO paged_ocr_budgets_old")
    bind.exec_driver_sql(budgets_sql)
    bind.exec_driver_sql(
        f"INSERT INTO paged_ocr_budgets ({BUDGET_COLUMNS}) "
        f"SELECT {BUDGET_COLUMNS} FROM paged_ocr_budgets_old"
    )
    bind.exec_driver_sql(calls_sql)
    bind.exec_driver_sql(
        f"INSERT INTO paged_ocr_calls ({CALL_COLUMNS}) "
        f"SELECT {CALL_COLUMNS} FROM paged_ocr_calls_old"
    )
    bind.exec_driver_sql("DROP TABLE paged_ocr_calls_old")
    bind.exec_driver_sql("DROP TABLE paged_ocr_budgets_old")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _rebuild_sqlite(_without_check)
        return
    for check in sa.inspect(bind).get_check_constraints("paged_ocr_budgets"):
        if "used_calls" in check["sqltext"]:
            op.drop_constraint(check["name"], "paged_ocr_budgets", type_="check")


def downgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        _rebuild_sqlite(_with_check)
        return
    op.create_check_constraint("paged_ocr_budgets_check", "paged_ocr_budgets", CHECK)
