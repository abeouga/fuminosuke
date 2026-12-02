"""Data rules seen from the API and service entry points.

Each test calls an entry point and checks what it returns and what remains stored, so it
holds whether a rule is kept by the database schema or by the application code.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.ai.api_budget import ApiBudget
from app.core.config import Settings
from app.core.errors import AppError
from app.db.base import Base
from app.db.models import (
    ConfirmedResult,
    DocumentSeriesLink,
    DocumentTemplateMove,
    JobArtifact,
    JobEvent,
    JobInput,
    OcrResult,
    OcrResultRevision,
    PagedOcrBudget,
    PagedOcrCall,
    ProcessingJob,
    Template,
    TemplateCandidateBinding,
    TemplateCandidateSet,
    TemplateDisplayName,
    TemplateDocumentName,
    TemplateFieldHint,
    TemplateFieldMemory,
    TemplateItemJoin,
    TemplateTrash,
    TemplateVersion,
)
from app.db.mutation_models import OcrConfirmationRevision
from app.db.session import Database
from app.domain.ocr_models import ReadingStatus
from app.main import create_app
from app.ocr.base import OcrProviderResponse
from app.ocr.deterministic_mapper import build_mapped_document
from app.ocr.transcription_models import TranscriptionBatch, TranscriptionItem
from app.services import ocr_workflow_service, template_field_memory_service
from app.services.job_service import JobService, UploadPayload
from app.services.paged_ocr_budget import PagedCallBudget, budget_policy, initialize_budget
from app.services.print_layout_service import digest
from app.services.template_candidate_service import TemplateCandidateService
from app.services.template_field_memory_service import TemplateFieldMemoryService
from tests.synthetic.image_factory import encode_png, ledger_image


def _active_version(client: TestClient, name: str = "台帳") -> tuple[str, str]:
    """An ACTIVE template version with two text fields (金額, 備考)."""
    state = client.app.state
    clean_image = ledger_image()
    clean_bytes = encode_png(clean_image)
    height, width = clean_image.shape[:2]
    clean_path = state.storage.write_bytes(f"fixture/{name}/clean.png", clean_bytes)
    with state.database.session() as session:
        source = ProcessingJob(
            job_type="PREPARE_TEMPLATE", status="CONFIRMED", request_hash="p" * 64,
            config_snapshot_json={},
        )
        template = Template(name=name, document_type="ledger")
        session.add_all([source, template])
        session.flush()
        artifact = JobArtifact(
            job_id=source.id, attempt_number=1, artifact_name="cleanTemplate",
            media_type="image/png", relative_path=clean_path,
            sha256=hashlib.sha256(clean_bytes).hexdigest(), width=width, height=height,
        )
        session.add(artifact)
        session.flush()
        config_path = state.storage.write_text(f"fixture/{name}/template.json", json.dumps({
            "templateId": template.id, "templateVersion": 1, "name": name,
            "canonicalWidth": width, "canonicalHeight": height,
            "registration": {
                "preferredMethod": "ORB_HOMOGRAPHY", "minFeatureMatches": 4, "minInliers": 4,
                "minInlierRatio": 0.1, "maxReprojectionErrorPx": 10, "minEccScore": 0.1,
            },
            "regions": [],
            "fieldMappings": [
                {"mappingId": "amount", "targetPath": "fields.amount", "label": "金額",
                 "x": 120, "y": 20, "width": 240, "height": 80, "padding": 0, "enabled": True},
                {"mappingId": "note", "targetPath": "fields.note", "label": "備考",
                 "x": 120, "y": 120, "width": 240, "height": 80, "padding": 0, "enabled": True},
            ],
            "marks": [],
        }))
        version = TemplateVersion(
            template_id=template.id, version_number=1, mode="REFERENCE_TEMPLATE",
            status="ACTIVE", canonical_width=width, canonical_height=height,
            source_job_id=source.id, clean_template_artifact_id=artifact.id,
            config_relative_path=config_path, quality_json={"layoutVerified": True},
            layout_json={},
        )
        session.add(version)
        session.flush()
        template.active_version_id = version.id
        session.commit()
        return template.id, version.id


def _read(client: TestClient, version_id: str, *, seed: int = 51, key: str | None = None,
          predecessor: str | None = None):
    """POST /ocr-jobs and wait until the reading is ready for review."""
    form = {"templateVersionId": version_id}
    if predecessor is not None:
        form["predecessorJobId"] = predecessor
    response = client.post(
        "/api/v1/ocr-jobs", data=form,
        files={"file": ("doc.png", encode_png(ledger_image(handwriting_seed=seed)), "image/png")},
        headers={"Idempotency-Key": key} if key else {},
    )
    if response.status_code == 202:
        job_id = response.json()["jobId"]
        for _ in range(1000):
            if client.get(f"/api/v1/jobs/{job_id}").json()["status"] in {
                "REVIEW_REQUIRED", "FAILED",
            }:
                break
            time.sleep(0.01)
        assert client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "REVIEW_REQUIRED"
    return response


def _confirmed(client: TestClient, version_id: str, **kwargs) -> str:
    job_id = _read(client, version_id, **kwargs).json()["jobId"]
    revision = client.get(f"/api/v1/ocr-jobs/{job_id}/result").json()["revision"]
    response = client.post(f"/api/v1/ocr-jobs/{job_id}/confirm", json={"baseRevision": revision})
    assert response.status_code == 200, response.text
    return job_id


def _count(client: TestClient, column, value) -> int:
    with client.app.state.database.session() as session:
        return session.scalar(select(func.count()).where(column == value))


class _ReadsWithDot:
    """Stands in for the external OCR: every field reads 「50.000」."""

    async def extract(self, request):
        items = [
            TranscriptionItem(
                mapping_id=region.region_id, raw="50.000", status=ReadingStatus.READABLE,
                alternatives=[], review_reason=None, matched_candidate=None, is_ditto=False,
            )
            for region in request.regions
        ]
        return OcrProviderResponse(
            document=build_mapped_document(request, TranscriptionBatch(items=items)),
            provider="mock", model_id="fixture", prompt_version="fixture", api_call_count=0,
        )


def _corrected_and_confirmed(client: TestClient, version_id: str) -> str:
    """A reading of 「50.000」 corrected to 「50,000」 and confirmed (no learning runs)."""
    job_id = _read(client, version_id).json()["jobId"]
    result = client.get(f"/api/v1/ocr-jobs/{job_id}/result").json()
    fields = result["result"]["fields"]
    fields["amount"] = {**fields["amount"], "raw": "50,000", "normalized": "50,000"}
    corrected = client.put(
        f"/api/v1/ocr-jobs/{job_id}/corrections",
        json={"baseRevision": result["revision"], "fields": fields, "reviewItems": []},
    )
    assert corrected.status_code == 200, corrected.text
    client.app.state.ocr_result_service.confirm(job_id, base_revision=corrected.json()["revision"])
    return job_id


def _learns_comma_rule(monkeypatch) -> None:
    """Stands in for the external AI that turns corrections into a writing rule."""

    async def ask(key, budget, payload):
        await asyncio.sleep(0)  # lets a concurrent learning run in between
        return template_field_memory_service._Answer(rules=[
            template_field_memory_service._Rule(index=0, rule="千の位の区切りはカンマで書く"),
        ])

    monkeypatch.setattr(template_field_memory_service, "_ask", ask)


def _paged_job(client: TestClient, max_calls: int) -> tuple[str, str]:
    """A multi-page job being read, with its call budget initialized at acceptance."""
    bundle = {
        "ocrCallBudget": budget_policy(max_calls),
        "executionConfig": {"ocr": {"max_calls_per_job": max_calls}},
        "pages": [{"pageId": "page-1", "ocrProvider": "openai", "ocrEnabled": True}],
    }
    snapshot = {"jobPages": bundle, "jobPagesSha256": digest(bundle)}
    with client.app.state.database.session() as session:
        job = ProcessingJob(
            job_type="EXTRACT_DOCUMENT", status="PROCESSING", request_hash="b" * 64,
            config_snapshot_json=snapshot,
        )
        session.add(job)
        session.flush()
        initialize_budget(session, job)
        session.commit()
        return job.id, snapshot["jobPagesSha256"]


class _Queue:
    async def enqueue(self, job_id: str) -> None:
        pass


def _concurrently(count: int, call: Callable[[], object]) -> tuple[list[object], list[Exception]]:
    barrier = threading.Barrier(count)
    results: list[object] = []
    errors: list[Exception] = []

    def run() -> None:
        barrier.wait()
        try:
            results.append(call())
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=run) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results, errors


# --- Values and ranges ---------------------------------------------------------------


def test_voice_streams_reserve_at_most_300_seconds_until_20_minutes_are_used(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(
        editing_api_enabled=True, voice_provider="openai", openai_api_key="test-only",
    )
    database = Database(settings.database)
    Base.metadata.create_all(database.engine)
    database.dispose()
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        _, version_id = _active_version(client)
        session = client.post("/api/v1/editing/sessions", json={
            "resource": {"kind": "template", "id": version_id},
            "viewInstanceId": "view-1", "mode": "continuous",
        }).json()
        url = f"/api/v1/editing/sessions/{session['sessionId']}/voice/streams"
        headers = {"X-Editing-Session": session["token"]}

        granted = [client.post(url, headers=headers) for _ in range(4)]
        refused = client.post(url, headers=headers)

        assert [r.status_code for r in granted] == [200] * 4
        assert [r.json()["seconds"] for r in granted] == [300] * 4
        assert refused.status_code == 429
        assert refused.json()["code"] == "VOICE_TIME_EXHAUSTED"
        assert client.get("/api/v1/editing/voice/status").json()["secondsRemaining"] == 0


# --- Calls to the external AI per multi-page reading --------------------------------


def test_paged_ocr_reservations_never_exceed_the_accepted_limit(client: TestClient) -> None:
    job_id, snapshot_sha = _paged_job(client, max_calls=3)
    budget = PagedCallBudget(client.app.state.database, job_id, "page-1", 1, snapshot_sha)

    reserved, errors = _concurrently(8, budget.reserve)

    assert errors == []
    assert sorted(r for r in reserved if r is not None) == [1, 2, 3]
    assert budget.reserve() is None
    assert budget.remaining() == 0
    with client.app.state.database.session() as session:
        assert session.get(PagedOcrBudget, job_id).used_calls == 3


def test_paged_ocr_reservations_keep_the_calls_of_later_pages(client: TestClient) -> None:
    job_id, snapshot_sha = _paged_job(client, max_calls=3)
    budget = PagedCallBudget(
        client.app.state.database, job_id, "page-1", 1, snapshot_sha, protected_calls=1,
    )

    assert [budget.reserve() for _ in range(3)] == [1, 2, None]
    assert budget.remaining() == 0


# --- What goes with a deleted job or template ----------------------------------------


def test_deleting_a_document_removes_everything_stored_for_it(client: TestClient) -> None:
    template_id, version_id = _active_version(client, "移動元")
    other_template_id, _ = _active_version(client, "移動先")
    job_id = _confirmed(client, version_id)
    moved = client.delete(f"/api/v1/templates/{template_id}", params={"moveTo": other_template_id})
    assert moved.status_code == 200, moved.text
    with client.app.state.database.session() as session:
        result_id = session.scalar(select(OcrResult.id).where(OcrResult.job_id == job_id))
    dependents = [
        (JobInput.job_id, job_id), (JobArtifact.job_id, job_id), (JobEvent.job_id, job_id),
        (OcrResult.job_id, job_id), (OcrResultRevision.ocr_result_id, result_id),
        (ConfirmedResult.job_id, job_id), (OcrConfirmationRevision.job_id, job_id),
        (DocumentTemplateMove.job_id, job_id),
    ]
    assert all(_count(client, column, value) > 0 for column, value in dependents)

    deleted = client.delete(f"/api/v1/jobs/{job_id}", params={"confirm": True})

    assert deleted.status_code == 204
    assert client.get(f"/api/v1/jobs/{job_id}").status_code == 404
    assert {str(column): _count(client, column, value) for column, value in dependents} == {
        str(column): 0 for column, _ in dependents
    }


def test_deleting_an_update_lets_the_earlier_document_be_updated_again(
    client: TestClient,
) -> None:
    _, version_id = _active_version(client)
    earlier = _confirmed(client, version_id)
    update = _read(client, version_id, seed=52, predecessor=earlier).json()["jobId"]

    def selectable() -> bool:
        items = client.get(
            "/api/v1/document-series/candidates", params={"templateVersionId": version_id},
        ).json()["items"]
        return next(item for item in items if item["jobId"] == earlier)["selectable"]

    assert selectable() is False
    assert client.delete(f"/api/v1/jobs/{update}").status_code == 204

    assert _count(client, DocumentSeriesLink.job_id, update) == 0
    assert selectable() is True
    assert _read(client, version_id, seed=53, predecessor=earlier).status_code == 202


def test_deleting_a_paged_job_removes_its_call_ledger(client: TestClient) -> None:
    job_id, snapshot_sha = _paged_job(client, max_calls=2)
    PagedCallBudget(client.app.state.database, job_id, "page-1", 1, snapshot_sha).reserve()
    with client.app.state.database.session() as session:
        session.get(ProcessingJob, job_id).status = "FAILED"
        session.commit()

    assert client.delete(f"/api/v1/jobs/{job_id}").status_code == 204

    assert _count(client, PagedOcrBudget.job_id, job_id) == 0
    assert _count(client, PagedOcrCall.job_id, job_id) == 0


def test_emptying_the_trash_removes_the_template_its_settings_and_documents(
    client: TestClient, monkeypatch, settings_factory: Callable[..., Settings],
) -> None:
    monkeypatch.setattr(ocr_workflow_service, "MockOcrProvider", _ReadsWithDot)
    _learns_comma_rule(monkeypatch)
    state = client.app.state
    template_id, version_id = _active_version(client)
    with state.database.session() as session:
        source_job_id = session.get(TemplateVersion, version_id).source_job_id
    job_id = _corrected_and_confirmed(client, version_id)
    asyncio.run(TemplateFieldMemoryService(state.database, state.storage).learn(
        job_id, settings_factory(openai_api_key="test-only"), ApiBudget(state.database),
    ))
    base = f"/api/v1/templates/{template_id}"
    assert client.put(f"{base}/display-names", json={
        "targetPath": "fields.amount", "displayName": "合計金額",
    }).status_code == 200
    assert client.put(f"{base}/document-name", json={
        "rule": {"fieldPaths": ["fields.amount"]},
    }).status_code == 200
    assert client.put(f"{base}/item-joins", json={"items": [{
        "name": "金額と備考", "members": [{"targetPath": "fields.amount"},
                                     {"targetPath": "fields.note"}],
    }]}).status_code == 200
    revision = client.get(
        f"{base}/field-settings", params={"templateVersionId": version_id},
    ).json()["resourceRevision"]
    assert client.put(f"{base}/field-settings", json={
        "expectedRevision": revision, "templateVersionId": version_id,
        "items": [{"targetPatterns": ["fields.amount"], "keywords": ["円"]}],
    }).status_code == 200
    candidates = TemplateCandidateService(state.database, state.storage)
    candidates.replace_settings(
        template_id, version_id,
        [{"name": "単位", "values": ["円"], "targetPatterns": ["fields.note"]}],
        expected_revision=candidates.get_settings(template_id, version_id)["resourceRevision"],
    )
    by_template = [
        TemplateVersion.template_id, TemplateDisplayName.template_id,
        TemplateDocumentName.template_id, TemplateItemJoin.template_id,
        TemplateFieldHint.template_id, TemplateFieldMemory.template_id,
        TemplateCandidateSet.template_id, TemplateCandidateBinding.template_id,
    ]
    assert all(_count(client, column, template_id) > 0 for column in by_template)

    assert client.delete(base).status_code == 200
    assert _count(client, TemplateTrash.template_id, template_id) == 1
    assert client.delete(f"/api/v1/template-trash/{template_id}").status_code == 204

    assert client.get(base).status_code == 404
    assert client.get(f"/api/v1/jobs/{job_id}").status_code == 404
    assert client.get(f"/api/v1/jobs/{source_job_id}").status_code == 404
    remaining = [*by_template, TemplateTrash.template_id]
    assert {str(c): _count(client, c, template_id) for c in remaining} == {
        str(c): 0 for c in remaining
    }
    assert _count(client, OcrResult.job_id, job_id) == 0


# --- The same request twice ------------------------------------------------------------


def test_a_resent_update_returns_its_job_and_a_second_update_is_refused(
    client: TestClient,
) -> None:
    _, version_id = _active_version(client)
    earlier = _confirmed(client, version_id)

    first = _read(client, version_id, seed=52, key="update-1", predecessor=earlier)
    resent = _read(client, version_id, seed=52, key="update-1", predecessor=earlier)
    second = _read(client, version_id, seed=53, key="update-2", predecessor=earlier)

    assert first.status_code == resent.status_code == 202
    assert resent.json()["jobId"] == first.json()["jobId"]
    assert second.status_code == 409
    assert second.json()["code"] == "SERIES_SUCCESSOR_EXISTS"
    assert _count(client, DocumentSeriesLink.predecessor_job_id, earlier) == 1


def test_concurrent_submissions_with_one_key_create_one_job(client: TestClient) -> None:
    state = client.app.state
    _, version_id = _active_version(client)
    jobs = JobService(
        settings=state.settings, database=state.database, storage=state.storage, runner=_Queue(),
    )
    image = encode_png(ledger_image(handwriting_seed=51))

    accepted, errors = _concurrently(4, lambda: asyncio.run(jobs.create_ocr_job(
        template_version_id=version_id, upload=UploadPayload(image, "image/png"),
        ocr_enabled=True, idempotency_key="same-submission",
    )))

    assert errors == []
    assert len({job.id for job in accepted}) == 1
    assert _count(client, ProcessingJob.idempotency_key, "same-submission") == 1


def test_concurrent_updates_of_one_document_create_one_update(client: TestClient) -> None:
    state = client.app.state
    _, version_id = _active_version(client)
    earlier = _confirmed(client, version_id)
    jobs = JobService(
        settings=state.settings, database=state.database, storage=state.storage, runner=_Queue(),
    )
    image = encode_png(ledger_image(handwriting_seed=52))

    accepted, errors = _concurrently(4, lambda: asyncio.run(jobs.create_ocr_job(
        template_version_id=version_id, upload=UploadPayload(image, "image/png"),
        ocr_enabled=True, idempotency_key=None, predecessor_job_id=earlier,
    )))

    assert len(accepted) == 1
    assert [(type(e), getattr(e, "code", None)) for e in errors] == [
        (AppError, "SERIES_SUCCESSOR_EXISTS")
    ] * 3
    assert _count(client, DocumentSeriesLink.predecessor_job_id, earlier) == 1


def test_one_confirmation_is_learned_from_once(
    client: TestClient, monkeypatch, settings_factory: Callable[..., Settings],
) -> None:
    monkeypatch.setattr(ocr_workflow_service, "MockOcrProvider", _ReadsWithDot)
    _learns_comma_rule(monkeypatch)
    state = client.app.state
    template_id, version_id = _active_version(client)
    job_id = _corrected_and_confirmed(client, version_id)
    service = TemplateFieldMemoryService(state.database, state.storage)
    settings = settings_factory(openai_api_key="test-only")

    def learn() -> object:
        return service.learn(job_id, settings, ApiBudget(state.database))

    async def twice_at_once() -> None:
        await asyncio.gather(learn(), learn())

    asyncio.run(twice_at_once())
    asyncio.run(learn())

    memory = client.get(
        f"/api/v1/templates/{template_id}/memory", params={"templateVersionId": version_id},
    ).json()["items"]
    assert [(item["rule"], item["hitCount"]) for item in memory] == [
        ("千の位の区切りはカンマで書く", 1)
    ]


# --- Revision numbers, one-to-one records and references ------------------------------


def test_revisions_never_repeat_and_a_document_has_one_confirmed_result(
    client: TestClient,
) -> None:
    _, version_id = _active_version(client)
    job_id = _read(client, version_id).json()["jobId"]
    base = f"/api/v1/ocr-jobs/{job_id}"
    fields = client.get(f"{base}/result").json()["result"]["fields"]
    fields["note"] = {**fields["note"], "raw": "済", "normalized": "済", "status": "readable"}
    correction = {"baseRevision": 1, "fields": fields, "reviewItems": []}

    assert client.put(f"{base}/corrections", json=correction).status_code == 200
    stale_correction = client.put(f"{base}/corrections", json=correction)
    stale_confirmation = client.post(f"{base}/confirm", json={"baseRevision": 1})
    assert client.post(f"{base}/confirm", json={"baseRevision": 2}).status_code == 200
    assert client.post(f"{base}/reopen", json={"baseRevision": 3}).status_code == 200
    assert client.post(f"{base}/confirm", json={"baseRevision": 4}).status_code == 200
    confirmed_twice = client.post(f"{base}/confirm", json={"baseRevision": 5})

    assert stale_correction.status_code == stale_confirmation.status_code == 409
    assert stale_correction.json()["code"] == stale_confirmation.json()["code"] == (
        "REVISION_CONFLICT"
    )
    assert confirmed_twice.status_code == 409
    with client.app.state.database.session() as session:
        results = session.scalars(select(OcrResult).where(OcrResult.job_id == job_id)).all()
        assert len(results) == 1
        assert session.scalars(
            select(OcrResultRevision.revision)
            .where(OcrResultRevision.ocr_result_id == results[0].id)
            .order_by(OcrResultRevision.revision)
        ).all() == [1, 2, 3, 4, 5]
        assert session.scalars(
            select(OcrConfirmationRevision.revision)
            .where(OcrConfirmationRevision.job_id == job_id)
            .order_by(OcrConfirmationRevision.revision)
        ).all() == [3, 5]
        confirmed = session.scalars(
            select(ConfirmedResult).where(ConfirmedResult.job_id == job_id)
        ).all()
        assert [row.ocr_result_revision for row in confirmed] == [5]


def test_template_settings_keep_one_entry_per_item(client: TestClient) -> None:
    state = client.app.state
    template_id, version_id = _active_version(client)
    base = f"/api/v1/templates/{template_id}"
    for name in ("合計金額", "請求金額"):
        client.put(
            f"{base}/display-names", json={"targetPath": "fields.amount", "displayName": name},
        )
    for paths in (["fields.amount"], ["fields.note"]):
        client.put(f"{base}/document-name", json={"rule": {"fieldPaths": paths}})
    candidates = TemplateCandidateService(state.database, state.storage)
    revision = candidates.get_settings(template_id, version_id)["resourceRevision"]
    duplicates = {
        "name": [{"name": "単位", "values": ["円"], "targetPatterns": ["fields.amount"]},
                 {"name": "単位", "values": ["kg"], "targetPatterns": ["fields.note"]}],
        "target": [{"name": "単位", "values": ["円"], "targetPatterns": ["fields.amount"]},
                   {"name": "通貨", "values": ["ドル"], "targetPatterns": ["fields.amount"]}],
    }
    refused = {}
    for kind, sets in duplicates.items():
        try:
            candidates.replace_settings(template_id, version_id, sets, expected_revision=revision)
        except AppError as error:
            refused[kind] = error.status

    assert client.get(f"{base}/display-names").json()["names"] == {"fields.amount": "請求金額"}
    assert _count(client, TemplateDisplayName.template_id, template_id) == 1
    assert client.get(f"{base}/document-name").json()["rule"]["fieldPaths"] == ["fields.note"]
    assert _count(client, TemplateDocumentName.template_id, template_id) == 1
    assert refused == {"name": 422, "target": 422}
    assert _count(client, TemplateCandidateSet.template_id, template_id) == 0


def test_references_to_missing_records_are_refused(client: TestClient) -> None:
    template_id, version_id = _active_version(client)
    _, other_version_id = _active_version(client, "別の台帳")

    unknown_version = _read(client, "0" * 36)
    unknown_earlier = _read(client, version_id, predecessor="0" * 36)
    unknown_move_target = client.delete(
        f"/api/v1/templates/{template_id}", params={"moveTo": "0" * 36},
    )
    other_templates_version = client.put(f"/api/v1/templates/{template_id}/field-settings", json={
        "expectedRevision": 1, "templateVersionId": other_version_id, "items": [],
    })

    assert (unknown_version.status_code, unknown_version.json()["code"]) == (
        404, "TEMPLATE_NOT_FOUND"
    )
    assert (unknown_earlier.status_code, unknown_earlier.json()["code"]) == (
        404, "SERIES_PREDECESSOR_NOT_FOUND"
    )
    assert (unknown_move_target.status_code, unknown_move_target.json()["code"]) == (
        422, "INVALID_MOVE_TARGET"
    )
    assert other_templates_version.status_code == 404
    assert _count(client, TemplateTrash.template_id, template_id) == 0
