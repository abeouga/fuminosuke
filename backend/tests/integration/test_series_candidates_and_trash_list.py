"""What the update-source candidates and the template trash list return.

Both lists read their extra details for all listed items at once; these tests pin the
contents and order so that reading them together keeps the per-item answers.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.db.models import ProcessingJob, Template, TemplateVersion
from tests.integration.test_data_integrity_rules import _active_version, _confirmed, _read

BUSY = "更新中の読み取りがあります。"
OTHER_VERSION = "テンプレートの版が違うため更新にできません。"


def _candidates(client: TestClient, version_id: str) -> list[tuple[str, bool, str | None]]:
    response = client.get(
        "/api/v1/document-series/candidates", params={"templateVersionId": version_id},
    )
    assert response.status_code == 200, response.text
    return [(item["jobId"], item["selectable"], item["reason"])
            for item in response.json()["items"]]


def _another_version(client: TestClient, version_id: str, *, number: int = 2,
                     source_job_id: str | None = None) -> str:
    """A second (draft) version of the same template, stored as a row only."""
    with client.app.state.database.session() as session:
        first = session.get(TemplateVersion, version_id)
        second = TemplateVersion(
            template_id=first.template_id, version_number=number, mode=first.mode,
            status="DRAFT", canonical_width=first.canonical_width,
            canonical_height=first.canonical_height,
            source_job_id=source_job_id or first.source_job_id,
            clean_template_artifact_id=first.clean_template_artifact_id,
            config_relative_path=first.config_relative_path,
            quality_json=first.quality_json, layout_json=first.layout_json,
        )
        session.add(second)
        session.commit()
        return second.id


def _source_job(client: TestClient, version_id: str) -> str:
    with client.app.state.database.session() as session:
        return session.get(TemplateVersion, version_id).source_job_id


def test_candidates_say_which_documents_can_be_updated(client: TestClient) -> None:
    _, version_id = _active_version(client)
    free = _confirmed(client, version_id, seed=51)
    held = _confirmed(client, version_id, seed=52)
    _read(client, version_id, seed=53, predecessor=held)
    replaced = _confirmed(client, version_id, seed=54)
    newer = _confirmed(client, version_id, seed=55, predecessor=replaced)
    released = _confirmed(client, version_id, seed=56)
    cancelled = _read(client, version_id, seed=57, predecessor=released).json()["jobId"]
    with client.app.state.database.session() as session:
        session.get(ProcessingJob, cancelled).status = "CANCELLED"
        session.commit()

    # Newest first; a document replaced by a confirmed update is not listed.
    assert _candidates(client, version_id) == [
        (released, True, None),
        (newer, True, None),
        (held, False, BUSY),
        (free, True, None),
    ]
    other = _another_version(client, version_id)
    assert _candidates(client, other) == [
        (released, False, OTHER_VERSION),
        (newer, False, OTHER_VERSION),
        (held, False, OTHER_VERSION),
        (free, False, OTHER_VERSION),
    ]


def test_trash_lists_each_template_with_its_document_count(client: TestClient) -> None:
    kept_id, kept_version = _active_version(client, "台帳A")
    kept_docs = [_read(client, kept_version, seed=seed).json()["jobId"] for seed in (51, 52)]
    # A later draft version: the trash shows the version that was active when deleted.
    _another_version(client, kept_version, source_job_id=kept_docs[0])
    moved_id, moved_version = _active_version(client, "台帳B")
    _read(client, moved_version, seed=53)
    target_id, target_version = _active_version(client, "台帳C")
    _read(client, target_version, seed=54)
    legacy_id, legacy_version = _active_version(client, "台帳D")
    legacy_newest = _another_version(client, legacy_version, source_job_id=kept_docs[1])

    assert client.delete(f"/api/v1/templates/{kept_id}").status_code == 200
    assert client.delete(
        f"/api/v1/templates/{moved_id}", params={"moveTo": target_id},
    ).status_code == 200
    # Emptied, but its version stays for the document moved to 台帳C: no longer listed.
    assert client.delete(f"/api/v1/template-trash/{moved_id}").status_code == 204
    assert client.delete(f"/api/v1/templates/{target_id}").status_code == 200
    # Deleted before the trash existed: no trash entry, the newest version is shown.
    legacy_at = datetime(2020, 1, 1, tzinfo=UTC)
    with client.app.state.database.session() as session:
        session.get(Template, legacy_id).archived_at = legacy_at
        session.commit()

    response = client.get("/api/v1/template-trash")
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [
        (item["templateId"], item["name"], item["documents"], item["sourceJobId"])
        for item in items
    ] == [
        (target_id, "台帳C", 2, _source_job(client, target_version)),
        (kept_id, "台帳A", 2, _source_job(client, kept_version)),
        (legacy_id, "台帳D", 0, _source_job(client, legacy_newest)),
    ]
    assert datetime.fromisoformat(items[2]["trashedAt"]) == legacy_at
