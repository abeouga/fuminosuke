"""Foreign keys no longer delete or empty rows by themselves (ON DELETE removed).

The application deletes the rows of a job, a template version or a template itself, children
first (app/repositories), so what goes with each is written in one place. The keys stay.

SQLite: env.py runs the migrations with foreign keys on, inside one transaction, where a table
rebuild would drop the old table and fire these very actions on its children (and
processing_jobs and template_versions set each other's columns to NULL). Removing an ON DELETE
clause does not change any stored row, so the CREATE TABLE text is edited in place, as SQLite
documents for removing foreign key constraints:
https://www.sqlite.org/lang_altertable.html#otheralter
PostgreSQL: each key is dropped and added again under the same name, still DEFERRABLE
INITIALLY IMMEDIATE where it was.
"""

import re
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision = "foreign_keys_without_on_delete"
down_revision = "paged_ocr_budget_check_drop"
branch_labels = None
depends_on = None

# (table, columns, referred table, referred columns, ON DELETE before this revision)
_KEYS: tuple[tuple[str, tuple[str, ...], str, tuple[str, ...], str], ...] = (
    ("assistant_proposals", ("session_id",), "assistant_sessions", ("id",), "CASCADE"),
    ("confirmed_results", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("document_series_links", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("document_template_moves", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("document_template_moves", ("template_id",), "templates", ("id",), "CASCADE"),
    ("job_artifacts", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("job_events", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("job_inputs", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("ocr_confirmation_revisions", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("ocr_result_revisions", ("ocr_result_id",), "ocr_results", ("id",), "CASCADE"),
    ("ocr_results", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("output_layout_template_revisions", ("template_version_id",), "template_versions", ("id",),
     "CASCADE"),
    ("output_layout_template_revisions", ("source_job_id",), "processing_jobs", ("id",),
     "SET NULL"),
    ("paged_confirmations", ("job_id",), "paged_reviews", ("job_id",), "CASCADE"),
    ("paged_ocr_budgets", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("paged_ocr_calls", ("job_id",), "paged_ocr_budgets", ("job_id",), "CASCADE"),
    ("paged_review_revisions", ("job_id",), "paged_reviews", ("job_id",), "CASCADE"),
    ("paged_reviews", ("job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("processing_jobs", ("template_version_id",), "template_versions", ("id",), "SET NULL"),
    ("template_authoring_revisions", ("template_version_id",), "template_versions", ("id",),
     "CASCADE"),
    ("template_candidate_bindings", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_candidate_bindings", ("candidate_set_id",), "template_candidate_sets", ("id",),
     "CASCADE"),
    ("template_candidate_sets", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_definition_revisions", ("template_version_id",), "template_versions", ("id",),
     "CASCADE"),
    ("template_display_names", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_document_names", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_field_hints", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_field_identities", ("template_version_id",), "template_versions", ("id",),
     "CASCADE"),
    ("template_field_memories", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_item_joins", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_logical_fields", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_package_identities", ("local_template_id",), "templates", ("id",), "CASCADE"),
    ("template_package_installations", ("publisher_id", "package_id"),
     "template_package_identities", ("publisher_id", "package_id"), "CASCADE"),
    ("template_package_installations", ("local_template_id",), "templates", ("id",), "CASCADE"),
    ("template_package_installations", ("local_template_version_id",), "template_versions",
     ("id",), "CASCADE"),
    ("template_package_installations", ("local_job_id",), "processing_jobs", ("id",), "CASCADE"),
    ("template_trash", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_versions", ("template_id",), "templates", ("id",), "CASCADE"),
    ("template_versions", ("source_job_id",), "processing_jobs", ("id",), "SET NULL"),
    ("template_versions", ("clean_template_artifact_id",), "job_artifacts", ("id",), "SET NULL"),
    ("template_versions", ("mask_artifact_id",), "job_artifacts", ("id",), "SET NULL"),
)


def upgrade() -> None:
    _set_on_delete(restore=False)


def downgrade() -> None:
    _set_on_delete(restore=True)


def _set_on_delete(*, restore: bool) -> None:
    if op.get_bind().dialect.name == "sqlite":
        _sqlite(restore=restore)
    else:
        _postgresql(restore=restore)


def _sqlite(*, restore: bool) -> None:
    """Tables an earlier revision created from the models already have no ON DELETE."""
    bind = op.get_bind()
    version = bind.exec_driver_sql("PRAGMA schema_version").scalar_one()
    bind.exec_driver_sql("PRAGMA writable_schema=ON")
    for table in sorted({key[0] for key in _KEYS}):
        sql = bind.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).scalar_one()
        for name, columns, parent, parent_columns, action in _KEYS:
            if name != table:
                continue
            key = (
                rf"(FOREIGN KEY\s*\({_names(columns)}\)\s*"
                rf"REFERENCES\s+{_names([parent])}\s*\({_names(parent_columns)}\))"
            )
            if restore:
                sql = re.sub(key + r"(?!\s+ON DELETE)", rf"\1 ON DELETE {action}", sql)
            else:
                sql = re.sub(key + rf"\s+ON DELETE {action}", r"\1", sql)
        bind.exec_driver_sql(
            "UPDATE sqlite_master SET sql=? WHERE type='table' AND name=?", (sql, table)
        )
    bind.exec_driver_sql(f"PRAGMA schema_version={version + 1}")
    bind.exec_driver_sql("PRAGMA writable_schema=OFF")


def _postgresql(*, restore: bool) -> None:
    inspector = sa.inspect(op.get_bind())
    for table, columns, parent, parent_columns, action in _KEYS:
        key = next(
            found for found in inspector.get_foreign_keys(table)
            if tuple(found["constrained_columns"]) == columns and found["referred_table"] == parent
        )
        options = key.get("options", {})
        op.drop_constraint(key["name"], table, type_="foreignkey")
        op.create_foreign_key(
            key["name"], table, parent, list(columns), list(parent_columns),
            ondelete=action if restore else None,
            deferrable=options.get("deferrable"), initially=options.get("initially"),
        )


def _names(names: Sequence[str]) -> str:
    """Column or table names as SQLite stores them, quoted or not (a rename quotes them)."""
    return r"\s*,\s*".join(rf'"?{re.escape(name)}"?' for name in names)
