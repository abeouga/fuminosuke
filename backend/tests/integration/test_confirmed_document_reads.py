"""Confirmed documents as every entry point that lists, reads, searches or adds them up sees them.

The answers are pinned as the entry points gave them while each document was read on its own
(``confirmed-document-reads.json``). Each entry point is then asked on a shelf twice as large,
to see that it asks the database, and the MCP tools ask the API, no more often.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.core.config import RawSettings, Settings
from app.db.base import Base
from app.db.models import PagedReview, PagedReviewRevision, ProcessingJob, TemplateVersion
from app.db.session import Database
from app.domain.template_config import TemplateConfig
from app.main import create_app
from app.mcp_server import server as mcp_server
from app.mcp_server.client import FuminosukeClient
from app.services.paged_document_snapshot import output_bindings
from app.services.print_layout_service import digest
from tests.integration.test_data_integrity_rules import _active_version, _read

STRUCTURED = "/api/v2/structured"
PINNED = Path(__file__).parents[1] / "fixtures" / "confirmed-document-reads.json"


@contextmanager
def _app(data_dir: Path) -> Iterator[TestClient]:
    settings = Settings.from_raw(RawSettings(
        _env_file=None, app_env="test", data_dir=data_dir,
        database_url=f"sqlite:///{(data_dir / 'app.db').as_posix()}",
        log_file=data_dir / "logs" / "app.log", ocr_provider="mock",
        ocr_text_recognition_toggle_enabled=True, structured_data_enabled=True,
    ))
    database = Database(settings.database)
    Base.metadata.create_all(database.engine)
    database.dispose()
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        yield client


def _confirmed(client: TestClient, version_id: str, amount: str, note: str, *, seed: int,
               predecessor: str | None = None) -> str:
    """A reading with 金額 and 備考 corrected to these values, confirmed."""
    job_id = _read(client, version_id, seed=seed, predecessor=predecessor).json()["jobId"]
    result = client.get(f"/api/v1/ocr-jobs/{job_id}/result").json()
    fields = result["result"]["fields"]
    for key, value in (("amount", amount), ("note", note)):
        fields[key] = {**fields[key], "raw": value, "normalized": value, "status": "readable"}
    corrected = client.put(f"/api/v1/ocr-jobs/{job_id}/corrections", json={
        "baseRevision": result["revision"], "fields": fields, "reviewItems": [],
    })
    assert corrected.status_code == 200, corrected.text
    confirmed = client.post(
        f"/api/v1/ocr-jobs/{job_id}/confirm", json={"baseRevision": corrected.json()["revision"]},
    )
    assert confirmed.status_code == 200, confirmed.text
    return job_id


def _paged(client: TestClient, single_job_id: str, amount: str, note: str) -> str:
    """A two-page document of the single document's template (金額 on page 1, 備考 on page 2),
    confirmed through the API. Its acceptance is stored as rows: accepting a multi-page
    reading needs a print layout and a workbook, which this shelf has no use for."""
    state = client.app.state
    reading = client.get(f"/api/v1/ocr-jobs/{single_job_id}/result").json()["result"]
    with state.database.session() as session:
        single = session.get(ProcessingJob, single_job_id)
        version = session.get(TemplateVersion, single.template_version_id)
        accepted = single.config_snapshot_json
        config = TemplateConfig.model_validate_json(
            state.storage.read_bytes(version.config_relative_path),
        ).model_dump(mode="json", by_alias=True)
    mappings = {m["mappingId"]: m for m in config["fieldMappings"]}
    pages, results = [], {}
    for number, (key, value) in enumerate((("amount", amount), ("note", note)), start=1):
        page_id = f"page-{number}"
        pages.append({
            "pageId": page_id, "pageNumber": number, "pageRange": "A1:D10",
            "inputId": f"input-{number}", "inputRevision": 1, "inputSha256": "0" * 64,
            "templateSnapshot": {"cleanTemplateSha256": "0" * 64},
            "fieldMappings": [mappings[key]],
            "fields": [{"cellId": f"c{number}", "sourceRange": f"B{number}", "bindings": [
                {"mappingId": key, "targetPath": mappings[key]["targetPath"]},
            ]}],
        })
        document = copy.deepcopy(reading)
        for other, field in document["fields"].items():
            field.update(raw=None, normalized=None)
            if other == key:
                field.update(raw=value, normalized=value, status="readable")
        results[page_id] = {"result": document, "validation": {"valid": True}}
    workbook = {"sha256": "0" * 64}
    bundle = {
        "schemaVersion": 2, "pages": pages,
        "printLayout": {"sourceSha256": "0" * 64, "sheetName": "S", "layoutSha256": digest({})},
        "documentSnapshot": {
            "schemaVersion": 1, "templateId": version.template_id,
            "templateVersionId": version.id, "config": config, "layout": {},
            "reviewStructure": accepted["reviewStructure"],
            "logicalFieldIds": accepted["logicalFieldIds"],
            "outputBindings": output_bindings(pages),
            "spreadsheetOutput": {"sourceWorkbook": workbook, "sourceSheetName": "S"},
            "sourceWorkbook": {"sha256": "0" * 64, "sourceIdentity": workbook},
        },
    }
    snapshot = {"jobPages": bundle, "jobPagesSha256": digest(bundle)}
    with state.database.session() as session:
        job = ProcessingJob(
            job_type="EXTRACT_DOCUMENT", status="REVIEW_REQUIRED", request_hash="p" * 64,
            template_version_id=version.id, config_snapshot_json=snapshot,
        )
        session.add(job)
        session.flush()
        session.add(PagedReview(
            job_id=job.id, snapshot_sha256=snapshot["jobPagesSha256"], raw_pages_json=results,
            current_pages_json=copy.deepcopy(results), revision=1,
        ))
        session.flush()
        session.add(
            PagedReviewRevision(job_id=job.id, revision=1, source="OCR", pages_json=results),
        )
        session.commit()
        job_id = job.id
    confirmed = client.post(f"/api/v1/ocr-jobs/{job_id}/page-review/confirm", json={
        "baseRevision": 1, "reviewedPageIds": ["page-1", "page-2"], "documentName": note,
    })
    assert confirmed.status_code == 200, confirmed.text
    return job_id


def _template(client: TestClient, name: str) -> tuple[str, str]:
    """A template whose documents are named by their 備考."""
    template_id, version_id = _active_version(client, name)
    named = client.put(f"/api/v1/templates/{template_id}/document-name", json={
        "rule": {"fieldPaths": ["fields.note"]},
    })
    assert named.status_code == 200, named.text
    return template_id, version_id


def _shelf(client: TestClient, copies: int) -> dict[str, str]:
    """台帳 and 日報. Each copy adds to 台帳 a document updated once, another document, a
    two-page document and an unconfirmed reading, a document to 日報, and a template moved to
    the trash with its document."""
    ids: dict[str, str] = {}
    ids["ledger"], ids["ledger_version"] = _template(client, "台帳")
    ids["daily"], daily = _template(client, "日報")
    seeds = iter(range(51, 100))
    for number in range(1, copies + 1):
        name = "" if number == 1 else str(number)
        key = "" if number == 1 else f"_{number}"
        ledger = ids["ledger_version"]
        first = _confirmed(client, ledger, "1,000", f"はじめ{name}", seed=next(seeds))
        ids[f"first{key}"] = first
        ids[f"update{key}"] = _confirmed(
            client, ledger, "1,500", f"はじめ{name}", seed=next(seeds), predecessor=first,
        )
        ids[f"second{key}"] = _confirmed(client, ledger, "1,500", f"ふたば{name}", seed=next(seeds))
        ids[f"paged{key}"] = _paged(client, ids[f"second{key}"], "1,500", f"よつば{name}")
        ids[f"open{key}"] = _read(client, ledger, seed=next(seeds)).json()["jobId"]
        ids[f"day{key}"] = _confirmed(client, daily, "300", f"みっか{name}", seed=next(seeds))
        ids[f"trashed{key}"], trashed = _template(client, f"旧台帳{name}")
        ids[f"thrown{key}"] = _confirmed(
            client, trashed, "9,999", f"すてた{name}", seed=next(seeds),
        )
        assert client.delete(f"/api/v1/templates/{ids[f'trashed{key}']}").status_code == 200
    return ids


@pytest.fixture(scope="module")
def shelves(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[int, Any]]:
    """The shelf at two sizes, each in its own app and database (read only by the tests)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PADDLEOCR_DISABLED", "1")
        with _app(tmp_path_factory.mktemp("one")) as one, \
                _app(tmp_path_factory.mktemp("two")) as two:
            yield {1: (one, _shelf(one, 1)), 2: (two, _shelf(two, 2))}


class _LocalApi(FuminosukeClient):
    """The MCP tools' client, sending to the app in this test and noting each call."""

    api: TestClient
    sent: list[str]

    def __init__(self, base_url: str, *, web_url: str | None = None) -> None:
        super().__init__(base_url, web_url=web_url)
        self._http.close()
        self._http = self.api

    def __exit__(self, *_: object) -> None:
        pass  # The test's client stays open for the next call.

    def _send(self, method: str, path: str, body: dict[str, Any] | None = None, *,
              params: dict[str, Any] | None = None) -> httpx.Response:
        self.sent.append(f"{method} {path}")
        return super()._send(method, path, body, params=params)


def _tool(client: TestClient, name: str, arguments: dict[str, Any]) -> tuple[Any, list[str]]:
    """An MCP tool run as the MCP server runs it, on the app in this test, and the API calls
    it made."""
    sent: list[str] = []
    local = type("Local", (_LocalApi,), {"api": client, "sent": sent})
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(mcp_server, "FuminosukeClient", local)
        server = mcp_server.build_server(str(client.base_url))
        result = asyncio.run(server.call_tool(name, arguments))
    assert not result.isError, result.content
    return result.structuredContent, sent


def _asked(client: TestClient, text: str) -> httpx.Response:
    """A question to a chat that has read nothing yet (it keeps what it read for a while)."""
    if hasattr(client.app.state, "structured_data"):
        del client.app.state.structured_data
    return client.post(f"{STRUCTURED}/questions", json={"text": text})


# What is asked of each entry point; the same on both shelves.
ASKED: dict[str, Callable[[TestClient, dict[str, str]], Any]] = {
    "list": lambda c, ids: c.get(f"{STRUCTURED}/documents"),
    "list by template": lambda c, ids: c.get(
        f"{STRUCTURED}/documents", params={"templateId": ids["ledger"]},
    ),
    "list by name": lambda c, ids: c.get(f"{STRUCTURED}/documents", params={"q": "ふたば"}),
    "list of one": lambda c, ids: c.get(f"{STRUCTURED}/documents", params={"limit": 1}),
    "document": lambda c, ids: c.get(f"{STRUCTURED}/documents/{ids['update']}"),
    "search": lambda c, ids: c.post(f"{STRUCTURED}/documents/search", json={
        "templateId": ids["ledger"], "fieldEquals": [{"label": "金額", "value": "1,500"}],
    }),
    "aggregation": lambda c, ids: c.post(f"{STRUCTURED}/aggregations", json={
        "templateId": ids["ledger"], "field": {"label": "金額"}, "operation": "sum",
    }),
    "chat": lambda c, ids: _asked(c, "金額は"),
    "mcp search_documents": lambda c, ids: _tool(c, "search_documents", {
        "template": "台帳", "field_equals": [{"field": "金額", "value": "1,500"}],
    }),
    "mcp aggregate": lambda c, ids: _tool(
        c, "aggregate", {"template": "台帳", "field": "金額", "operation": "sum"},
    ),
    "update candidates": lambda c, ids: c.get(
        "/api/v1/document-series/candidates", params={"templateVersionId": ids["ledger_version"]},
    ),
    "trash": lambda c, ids: c.get("/api/v1/template-trash"),
}

_TIME = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)(Z|[+-]\d\d:\d\d)?")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_QUESTION = re.compile(r"q_[0-9a-f]{32}")


def _names(client: TestClient, ids: dict[str, str]) -> dict[str, str]:
    """The shelf's ids, and those of the templates' versions and the jobs that prepared them."""
    names = {real: name for name, real in ids.items()}
    with client.app.state.database.session() as session:
        for version in session.scalars(select(TemplateVersion)):
            template = names[version.template_id]
            names.setdefault(version.id, f"version of {template}")
            names.setdefault(version.source_job_id, f"preparation of {template}")
    return names


def _plain(value: Any, names: dict[str, str]) -> Any:
    """The answer as it reads the same on every run: ids as their names in the shelf, other
    generated ids as <id>, and times with their digits as 0 (their form is kept)."""
    if isinstance(value, dict):
        return {key: _plain(item, names) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item, names) for item in value]
    if isinstance(value, str):
        for real, name in names.items():
            value = value.replace(real, f"<{name}>")
        value = _UUID.sub("<id>", _QUESTION.sub("q_<id>", value))
        return _TIME.sub(lambda m: re.sub(r"\d", "0", m[1]) + (m[2] or ""), value)
    return value


def _answer(client: TestClient, ids: dict[str, str], entry: str) -> Any:
    asked = ASKED[entry](client, ids)
    if isinstance(asked, httpx.Response):
        return {"status": asked.status_code, "body": asked.json()}
    return asked[0]  # What the MCP tool returns; how it calls the API is counted below.


def _statements(client: TestClient, call: Callable[[], object]) -> int:
    """How many statements the database is sent while ``call`` runs, asked once before so
    that setting up the app on the first request is not counted."""
    engine = client.app.state.database.engine
    count = 0

    def counted(*_args: object) -> None:
        nonlocal count
        count += 1

    call()
    event.listen(engine, "before_cursor_execute", counted)
    try:
        call()
    finally:
        event.remove(engine, "before_cursor_execute", counted)
    return count


# --- What each entry point answers --------------------------------------------------------


@pytest.mark.parametrize("entry", list(ASKED))
def test_each_entry_point_answers_as_before(shelves, entry: str) -> None:
    client, ids = shelves[1]
    pinned = json.loads(PINNED.read_text(encoding="utf-8"))

    assert _plain(_answer(client, ids, entry), _names(client, ids)) == pinned[entry]


def test_a_document_reads_the_same_whatever_its_state(shelves) -> None:
    client, ids = shelves[1]
    pinned = json.loads(PINNED.read_text(encoding="utf-8"))

    answers = {
        name: client.get(f"{STRUCTURED}/documents/{ids[name]}")
        for name in ("first", "paged", "open", "thrown")
    }

    # Replaced by its update but still readable; on two pages; not confirmed; its template
    # in the trash.
    assert {
        name: _plain({"status": r.status_code, "body": r.json()}, _names(client, ids))
        for name, r in answers.items()
    } == pinned["document by state"]


# --- How often the database and the API are asked ------------------------------------------


@pytest.mark.parametrize("entry", list(ASKED))
def test_twice_the_documents_ask_the_database_as_often(shelves, entry: str) -> None:
    counts = {
        size: _statements(client, lambda c=client, i=ids: ASKED[entry](c, i))
        for size, (client, ids) in shelves.items()
    }

    assert counts[1] == counts[2], counts


@pytest.mark.parametrize("entry", [e for e in ASKED if e.startswith("mcp ")])
def test_twice_the_documents_make_the_mcp_tools_call_the_api_as_often(
    shelves, entry: str,
) -> None:
    calls = {size: len(ASKED[entry](client, ids)[1]) for size, (client, ids) in shelves.items()}

    assert calls[1] == calls[2], calls
