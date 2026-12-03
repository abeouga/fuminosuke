"""The columns the list of confirmed documents narrows by, and the query that uses them.

``processing_jobs.listing_template_id`` and ``listing_search_text`` copy, from a job's
confirmed result, the values the list filters on: the template the document was read with
(the snapshot's) and its document name and identity values (folded as the search folds them).
They are NULL while the job has no confirmed result. The database does not keep them in step;
``refresh_listing`` does, inside every transaction that confirms a job, leaves a confirmation
(re-editing) or goes back to one. Nothing else about a confirmed result changes afterwards.

What can change without touching the job is read from its own table at query time instead:
the template a document was moved to (document_template_moves), templates in the trash
(templates.archived_at) and newer confirmed versions (document_series_links).

The columns only narrow the query: every listed job is still projected and checked as
before, so a value out of step can hide a document but never show a wrong one.
"""

from __future__ import annotations

import unicodedata
from typing import Any

from sqlalchemy import Select, func, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, aliased

from app.core.errors import AppError
from app.db.models import DocumentSeriesLink, DocumentTemplateMove, ProcessingJob, Template
from app.domain.enums import JobStatus, JobType

# Folded values are joined by a line break; the list checks each value on its own afterwards.
SEPARATOR = "\n"


def fold(value: str) -> str:
    """How the list compares text: width and case are ignored."""
    return unicodedata.normalize("NFKC", value).casefold()


def listing_values(document: dict[str, Any] | AppError) -> tuple[str | None, str | None]:
    """(listing_template_id, listing_search_text) of a projected document; NULLs when the
    job is not confirmed."""
    if isinstance(document, AppError):
        return None, None
    texts = [document.get("documentName")]
    texts.extend(item.get("value") for item in document["identity"])
    return document["templateId"], SEPARATOR.join(
        fold(text) for text in texts if isinstance(text, str)
    )


def refresh_listing(session: Session, job: ProcessingJob) -> None:
    """Rewrite the job's listing columns from its confirmed result, in the caller's
    transaction. Call it after the job's status and confirmed rows are set, before commit."""
    from app.structured.service import project_documents

    session.flush()
    document = project_documents(session, [job])[job.id]
    job.listing_template_id, job.listing_search_text = listing_values(document)


def fill_listings(connection: Connection, *, chunk: int = 200) -> None:
    """Fill the columns of every confirmed document (the migration that adds them)."""
    from app.structured.service import project_documents

    ids = connection.scalars(
        select(ProcessingJob.id).where(
            ProcessingJob.job_type == JobType.EXTRACT_DOCUMENT.value,
            ProcessingJob.status == JobStatus.CONFIRMED.value,
        )
    ).all()
    for start in range(0, len(ids), chunk):
        # Named columns only, so this keeps working when processing_jobs gains columns.
        jobs = connection.execute(
            select(
                ProcessingJob.id,
                ProcessingJob.status,
                ProcessingJob.template_version_id,
                ProcessingJob.config_snapshot_json,
                ProcessingJob.confirmed_at,
            ).where(ProcessingJob.id.in_(ids[start : start + chunk]))
        ).all()
        for job_id, document in project_documents(connection, jobs).items():
            template_id, search_text = listing_values(document)
            connection.execute(
                update(ProcessingJob.__table__)
                .where(ProcessingJob.__table__.c.id == job_id)
                .values(listing_template_id=template_id, listing_search_text=search_text)
            )


def listed_jobs(*, template_id: str | None, needle: str | None) -> Select[tuple[str]]:
    """Ids of the confirmed jobs the list may show, newest confirmation first, narrowed in SQL.

    ``needle`` is already folded. A match across two joined values is checked away by the
    caller, as is everything the projection decides.
    """
    owner = func.coalesce(DocumentTemplateMove.template_id, ProcessingJob.listing_template_id)
    successor = aliased(ProcessingJob)
    replaced = (
        select(DocumentSeriesLink.job_id)
        .join(successor, successor.id == DocumentSeriesLink.job_id)
        .where(
            DocumentSeriesLink.predecessor_job_id == ProcessingJob.id,
            successor.status == JobStatus.CONFIRMED.value,
        )
        .exists()
    )
    statement = (
        select(ProcessingJob.id)
        .outerjoin(DocumentTemplateMove, DocumentTemplateMove.job_id == ProcessingJob.id)
        .outerjoin(Template, Template.id == owner)
        .where(
            ProcessingJob.job_type == JobType.EXTRACT_DOCUMENT.value,
            ProcessingJob.status == JobStatus.CONFIRMED.value,
            ProcessingJob.listing_template_id.is_not(None),
            Template.archived_at.is_(None),
            ~replaced,
        )
        .order_by(
            ProcessingJob.confirmed_at.desc(),
            ProcessingJob.created_at.desc(),
            ProcessingJob.id.desc(),
        )
    )
    if template_id:
        statement = statement.where(owner == template_id)
    if needle is not None:
        statement = statement.where(
            ProcessingJob.listing_search_text.contains(needle, autoescape=True)
        )
    return statement
