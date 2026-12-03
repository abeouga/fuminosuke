"""The list of confirmed documents (GET /api/v2/structured/documents).

Documents are confirmed, re-edited, updated, moved and trashed through the same entry points
the screens use, and the list is checked for which documents it returns and in what order.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.db.models import PagedConfirmation, PagedReview, ProcessingJob, TemplateVersion
from app.structured.service import SUMMARY_KEYS, StructuredDocumentService, _Rows
from tests.integration.test_data_integrity_rules import _active_version, _read


def _with_identity(client: TestClient, version_id: str) -> None:
    """Tell documents of the version apart by 備考 (shown and searched as their identity)."""
    state = client.app.state
    with state.database.session() as session:
        path = session.get(TemplateVersion, version_id).config_relative_path
    config = json.loads(state.storage.resolve(path).read_text(encoding="utf-8"))
    config["documentIdentityFields"] = [{
        "mappingId": "note", "targetPath": "fields.note", "label": "備考",
        "matchRole": "primary", "displayRole": "title",
    }]
    state.storage.write_text(path, json.dumps(config))


def _template(client: TestClient, name: str) -> tuple[str, str]:
    template_id, version_id = _active_version(client, name)
    _with_identity(client, version_id)
    return template_id, version_id


def _confirm(
    client: TestClient, version_id: str, name: str, identity: str, *, seed: int,
    predecessor: str | None = None,
) -> str:
    """Read a document, write its 備考 and confirm it under ``name``."""
    job_id = _read(client, version_id, seed=seed, predecessor=predecessor).json()["jobId"]
    result = client.get(f"/api/v1/ocr-jobs/{job_id}/result").json()
    fields = result["result"]["fields"]
    fields["note"] = {
        **fields["note"], "raw": identity, "normalized": identity, "status": "readable",
    }
    corrected = client.put(
        f"/api/v1/ocr-jobs/{job_id}/corrections",
        json={"baseRevision": result["revision"], "fields": fields, "reviewItems": []},
    )
    assert corrected.status_code == 200, corrected.text
    client.app.state.ocr_result_service.confirm(
        job_id, base_revision=corrected.json()["revision"], document_name=name
    )
    return job_id


def _revision(client: TestClient, job_id: str) -> int:
    return client.get(f"/api/v1/ocr-jobs/{job_id}/result").json()["revision"]


@pytest.fixture
def shelf(client: TestClient) -> dict[str, str]:
    """Documents in every state the list tells apart, confirmed in the order written."""
    ids: dict[str, str] = {}
    ids["A"], version_a = _template(client, "台帳A")
    ids["B"], version_b = _template(client, "台帳B")
    ids["C"], version_c = _template(client, "台帳C")
    ids["D"], version_d = _template(client, "台帳D")
    ids["a1"] = _confirm(client, version_a, "牛の台帳 一号", "XY-001", seed=61)
    ids["a2"] = _confirm(client, version_a, "牛の台帳 二号", "XY-002", seed=62)
    ids["b1"] = _confirm(client, version_b, "牛の台帳 B", "XY-010", seed=63)
    ids["c1"] = _confirm(client, version_c, "移した書類", "MV-100", seed=64)
    ids["d1"] = _confirm(client, version_d, "ごみ箱の書類", "XY-900", seed=65)
    ids["a3"] = _confirm(client, version_a, "馬の記録", "ZZ-003", seed=66)
    # Re-edited and not confirmed again: not listed.
    ids["a4"] = _confirm(client, version_a, "再編集中の書類", "XY-004", seed=67)
    reopened = client.post(
        f"/api/v1/ocr-jobs/{ids['a4']}/reopen",
        json={"baseRevision": _revision(client, ids["a4"])},
    )
    assert reopened.status_code == 200, reopened.text
    # Re-edited and then left without confirming: listed again with its first confirmation.
    ids["a5"] = _confirm(client, version_a, "戻した書類", "XY-005", seed=68)
    client.post(
        f"/api/v1/ocr-jobs/{ids['a5']}/reopen",
        json={"baseRevision": _revision(client, ids["a5"])},
    )
    cancelled = client.post(
        f"/api/v1/ocr-jobs/{ids['a5']}/cancel-reopen",
        json={"baseRevision": _revision(client, ids["a5"])},
    )
    assert cancelled.status_code == 200, cancelled.text
    # An update of a1: only the newest version is listed.
    ids["a1u"] = _confirm(
        client, version_a, "牛の台帳 一号（更新）", "XY-001", seed=69,  # noqa: RUF001
        predecessor=ids["a1"],
    )
    # C is deleted with its documents moved to A; D goes to the trash with its document.
    moved = client.delete(f"/api/v1/templates/{ids['C']}", params={"moveTo": ids["A"]})
    assert moved.status_code == 200, moved.text
    assert client.delete(f"/api/v1/templates/{ids['D']}").status_code == 200
    return ids


# Newest confirmation first: a1 is replaced by its update, a4 is being re-edited and d1's
# template is in the trash.
ALL = ["a1u", "a5", "a3", "c1", "b1", "a2"]


def _listed(client: TestClient, **arguments) -> list[dict]:
    return StructuredDocumentService(client.app.state.database).list(**arguments)


def _ids(items: list[dict], shelf: dict[str, str]) -> list[str]:
    names = {job_id: name for name, job_id in shelf.items()}
    return [names[item["jobId"]] for item in items]


def test_the_list_returns_the_newest_confirmed_versions_newest_first(
    client: TestClient, shelf: dict[str, str]
) -> None:
    items = _listed(client, limit=1000)

    assert _ids(items, shelf) == ALL
    by_name = {name: item for name, item in zip(_ids(items, shelf), items, strict=True)}
    assert all(tuple(item) == SUMMARY_KEYS for item in items)
    assert by_name["a1u"]["seriesId"] == shelf["a1"]
    assert by_name["a1u"]["seriesVersion"] == 2
    assert by_name["a1u"]["documentName"] == "牛の台帳 一号（更新）"  # noqa: RUF001
    assert by_name["a1u"]["identity"][0]["value"] == "XY-001"
    assert by_name["c1"]["templateId"] == shelf["A"]
    assert by_name["c1"]["templateName"] == "台帳A"
    assert by_name["b1"]["templateId"] == shelf["B"]
    assert by_name["b1"]["templateName"] == "台帳B"
    assert by_name["b1"]["kind"] == "single"


def test_a_document_left_without_confirming_again_is_listed_by_its_first_confirmation(
    client: TestClient, shelf: dict[str, str]
) -> None:
    items = _listed(client, limit=1000, query="戻した")

    assert _ids(items, shelf) == ["a5"]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"limit": 2}, ["a1u", "a5"]),
        ({"limit": 1000, "template": "A"}, ["a1u", "a5", "a3", "c1", "a2"]),
        ({"limit": 2, "template": "A"}, ["a1u", "a5"]),
        ({"limit": 1000, "template": "B"}, ["b1"]),
        ({"limit": 1000, "template": "C"}, []),
        ({"limit": 1000, "template": "D"}, []),
        ({"limit": 1000, "query": "牛の台帳"}, ["a1u", "b1", "a2"]),
        ({"limit": 1, "query": "牛の台帳"}, ["a1u"]),
        # The identity is searched too, ignoring width and case.
        ({"limit": 1000, "query": "ｘｙ-00"}, ["a1u", "a5", "a2"]),  # noqa: RUF001
        ({"limit": 1000, "query": "  zz-003 "}, ["a3"]),
        ({"limit": 1000, "query": "XY-00", "template": "B"}, []),
        ({"limit": 1000, "query": "ごみ箱"}, []),
        ({"limit": 1000, "query": "再編集中"}, []),
        ({"limit": 1000, "query": "%"}, []),
        ({"limit": 1000, "query": "   "}, ALL),
    ],
)
def test_the_list_is_narrowed_by_template_words_and_count(
    client: TestClient, shelf: dict[str, str], arguments: dict, expected: list[str]
) -> None:
    template = arguments.pop("template", None)
    if template is not None:
        arguments["template_id"] = shelf[template]

    assert _ids(_listed(client, **arguments), shelf) == expected


@contextmanager
def _statements(client: TestClient) -> Iterator[list[str]]:
    engine = client.app.state.database.engine
    statements: list[str] = []

    def count(conn, cursor, statement, parameters, context, executemany) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", count)


def test_the_number_of_queries_does_not_grow_with_the_confirmed_documents(
    client: TestClient,
) -> None:
    _, version_id = _template(client, "台帳")
    for seed in (71, 72):
        _confirm(client, version_id, f"書類{seed}", f"N-{seed}", seed=seed)
    _listed(client, limit=20)  # The series table is looked up once per process.
    with _statements(client) as few:
        _listed(client, limit=20)
    for seed in (73, 74, 75, 76):
        _confirm(client, version_id, f"書類{seed}", f"N-{seed}", seed=seed)
    with _statements(client) as many:
        assert len(_listed(client, limit=20)) == 6
    with _statements(client) as limited:
        assert len(_listed(client, limit=2)) == 2

    print(f"queries: 2 documents {len(few)}, 6 documents {len(many)}, limit=2 {len(limited)}")
    assert len(many) == len(few)
    assert len(limited) <= len(few)


def test_listing_columns_follow_confirmation_reopening_and_cancelling(
    client: TestClient,
) -> None:
    template_id, version_id = _template(client, "台帳")
    job_id = _confirm(client, version_id, "Ａ号の書類", "Xy-7", seed=81)

    def columns() -> tuple[str | None, str | None]:
        with client.app.state.database.session() as session:
            job = session.get(ProcessingJob, job_id)
            return job.listing_template_id, job.listing_search_text

    assert columns() == (template_id, "a号の書類\nxy-7")
    client.post(f"/api/v1/ocr-jobs/{job_id}/reopen",
                json={"baseRevision": _revision(client, job_id)})
    assert columns() == (None, None)
    client.post(f"/api/v1/ocr-jobs/{job_id}/cancel-reopen",
                json={"baseRevision": _revision(client, job_id)})
    assert columns() == (template_id, "a号の書類\nxy-7")
    client.post(f"/api/v1/ocr-jobs/{job_id}/reopen",
                json={"baseRevision": _revision(client, job_id)})
    client.app.state.ocr_result_service.confirm(
        job_id, base_revision=_revision(client, job_id), document_name="別の名前"
    )
    assert columns() == (template_id, "別の名前\nxy-7")
    with client.app.state.database.session() as session:
        stored = session.scalars(select(ProcessingJob.listing_template_id)).all()
    # Only the confirmed reading has listing values; the template's own job has none.
    assert stored.count(template_id) == 1


def test_a_multi_page_document_is_read_with_the_confirmation_of_its_current_revision(
    client: TestClient,
) -> None:
    with client.app.state.database.session() as session:
        jobs = [
            ProcessingJob(job_type="EXTRACT_DOCUMENT", status="CONFIRMED",
                          request_hash=f"{n}" * 64, config_snapshot_json={"jobPages": {}})
            for n in (1, 2)
        ]
        session.add_all(jobs)
        session.flush()
        confirmed, reopened = jobs
        session.add_all([
            PagedReview(job_id=confirmed.id, snapshot_sha256="s", raw_pages_json={},
                        current_pages_json={}, revision=3),
            PagedReview(job_id=reopened.id, snapshot_sha256="s", raw_pages_json={},
                        current_pages_json={}, revision=2),
        ])
        session.flush()
        session.add_all([
            PagedConfirmation(job_id=job_id, revision=revision, snapshot_sha256="s",
                              pages_json={}, document_name=f"r{revision}")
            for job_id, revision in ((confirmed.id, 1), (confirmed.id, 3), (reopened.id, 1))
        ])
        session.flush()

        rows = _Rows(session, jobs)

        assert rows.paged[confirmed.id][0].revision == 3
        assert rows.paged[confirmed.id][1].document_name == "r3"
        assert rows.paged[reopened.id][1] is None
