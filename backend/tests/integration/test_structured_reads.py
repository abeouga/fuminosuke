"""Confirmed documents as aggregation, search, the chat and the field names read them."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.core.errors import AppError
from app.db.models import (
    ConfirmedResult,
    PagedConfirmation,
    PagedReview,
    ProcessingJob,
    TemplateItemJoin,
)
from app.structured.contracts import DocumentFilter, DocumentSearch
from app.structured.qa import QuestionEngine
from app.structured.query import StructuredQueryService
from app.structured.service import StructuredDocumentService
from tests.integration.test_data_integrity_rules import _active_version, _confirmed, _read


def _shelf(client: TestClient) -> dict[str, str]:
    """Two templates: 台帳 with an update and a joined item, 日報 with one document."""
    ids: dict[str, str] = {}
    ids["ledger"], ledger = _active_version(client, "台帳")
    ids["daily"], daily = _active_version(client, "日報")
    ids["first"] = _confirmed(client, ledger, seed=51)
    ids["second"] = _confirmed(client, ledger, seed=52)
    ids["update"] = _confirmed(client, ledger, seed=53, predecessor=ids["first"])
    ids["day"] = _confirmed(client, daily, seed=54)
    ids["open"] = _read(client, ledger, seed=55).json()["jobId"]
    values = {ids["second"]: ("50,000", "黒"), ids["day"]: ("1,200", "白")}
    with client.app.state.database.session() as session:
        session.add(TemplateItemJoin(
            template_id=ids["ledger"], position=0, name="金額と備考", kind="join", separator=" ",
            members_json=[{"targetPath": "fields.amount"}, {"targetPath": "fields.note"}],
        ))
        for row in session.scalars(select(ConfirmedResult)):
            if row.job_id in values:
                data = json.loads(json.dumps(row.confirmed_json))
                for key, value in zip(("amount", "note"), values[row.job_id], strict=True):
                    data["fields"][key].update(raw=value, normalized=value, status="readable")
                row.confirmed_json = data
        session.commit()
    return ids


@pytest.fixture
def shelf(client: TestClient) -> tuple[StructuredDocumentService, dict[str, str]]:
    return StructuredDocumentService(client.app.state.database), _shelf(client)


def _values(document: dict) -> dict[str, str | None]:
    return {f["label"]: f["value"] for f in document["fields"]}


def test_aggregation_and_search_read_the_newest_confirmed_documents(shelf) -> None:
    service, ids = shelf
    query = StructuredQueryService(service)

    documents, truncated = query.documents(DocumentFilter(template_id=ids["ledger"]))

    assert not truncated
    assert [d["jobId"] for d in documents] == [ids["update"], ids["second"]]
    assert [d["seriesVersion"] for d in documents] == [2, 1]
    assert _values(documents[1]) == {"金額": "50,000", "備考": "黒"}
    assert [(j["name"], j["value"]) for j in documents[1]["joinedFields"]] == [
        ("金額と備考", "50,000 黒")
    ]
    assert documents[1]["fields"][0]["cropUrl"].endswith("fieldCrop.amount.alignedColor")
    found = query.search(DocumentSearch(field_equals=[{"label": "備考", "value": "白"}]))
    assert [(i["jobId"], i["matchedFieldIds"]) for i in found["items"]] == [(ids["day"], ["note"])]
    assert service.field_names(ids["daily"]) == [
        {"label": "金額", "kind": "field", "tableTitle": None},
        {"label": "備考", "kind": "field", "tableTitle": None},
    ]


def test_a_document_not_confirmed_or_missing_is_refused(shelf) -> None:
    service, ids = shelf

    for job_id, status in ((ids["open"], 409), ("missing", 404)):
        with pytest.raises(AppError) as refused:
            service.get(job_id)
        assert refused.value.status == status
    assert service.get(ids["first"])["seriesVersion"] == 1  # Superseded, still readable.


def test_documents_read_together_are_each_as_read_alone(shelf) -> None:
    service, ids = shelf
    wanted = [ids["open"], "missing", ids["second"], ids["day"]]

    found = service.get_many(wanted)

    assert list(found) == wanted
    assert [getattr(found[job_id], "status", None) for job_id in wanted] == [409, 404, None, None]
    assert found[ids["second"]] == service.get(ids["second"])
    assert found[ids["day"]] == service.get(ids["day"])


def test_reading_more_documents_does_not_ask_the_database_more_often(client, shelf) -> None:
    service, ids = shelf
    engine = client.app.state.database.engine

    def statements(job_ids: list[str]) -> int:
        count = 0

        def counted(*_args: object) -> None:
            nonlocal count
            count += 1

        event.listen(engine, "before_cursor_execute", counted)
        try:
            service.get_many(job_ids)
        finally:
            event.remove(engine, "before_cursor_execute", counted)
        return count

    one = statements([ids["second"]])
    every = statements(
        [ids[key] for key in ("first", "second", "update", "day", "open")] + ["missing"]
    )

    assert one == every


def test_a_paged_document_is_read_only_with_the_confirmation_of_its_current_revision(
    client, shelf
) -> None:
    service, _ = shelf
    jobs: dict[int, str] = {}
    with client.app.state.database.session() as session:
        for confirmed_revision in (1, 2):
            job = ProcessingJob(
                job_type="EXTRACT_DOCUMENT", status="CONFIRMED", request_hash="c" * 64,
                config_snapshot_json={"jobPages": {"pages": []}, "jobPagesSha256": "x" * 64},
                confirmed_at=datetime.now(UTC),
            )
            session.add(job)
            session.flush()
            session.add(PagedReview(
                job_id=job.id, snapshot_sha256="s" * 64, raw_pages_json={}, current_pages_json={},
                revision=2, document_name="名前",
            ))
            session.flush()
            session.add(PagedConfirmation(
                job_id=job.id, revision=confirmed_revision, snapshot_sha256="s" * 64,
                pages_json={}, document_name="名前",
            ))
            jobs[confirmed_revision] = job.id
        session.commit()

    found = service.get_many([jobs[1], jobs[2]])

    # Confirmed at an earlier revision only: not confirmed. At the current one: the check goes
    # on to the accepted snapshot (here made unreadable on purpose).
    assert found[jobs[1]].code == "STRUCTURED_NOT_CONFIRMED"
    assert found[jobs[2]].code == "JOB_PAGE_SNAPSHOT_INVALID"


def test_the_chat_reads_the_documents_a_question_is_about(shelf) -> None:
    service, ids = shelf
    engine = QuestionEngine(service, None)

    named = asyncio.run(engine._documents("日報の備考は", None, {}, None, []))
    every = asyncio.run(engine._documents("金額は", None, {}, None, []))

    assert [d["jobId"] for d in named] == [ids["day"]]
    assert _values(named[0]) == {"金額": "1,200", "備考": "白"}
    assert [d["jobId"] for d in every] == [ids["day"], ids["update"], ids["second"]]
