"""MCP の search_documents・aggregate が返す根拠: 欄の位置・切り抜き・画面の値。

文之助の API は httpx.MockTransport の偽物で返し、呼ばれた回数も数える。
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from app.mcp_server import queries
from app.mcp_server.client import FuminosukeClient
from app.mcp_server.errors import Candidate
from app.mcp_server.models import FieldEquals

API = "http://fuminosuke.test"
WEB = "http://web.test"
DOCUMENTS_PATH = "/api/v2/structured/documents"


def _document(job_id: str, name: str, color: str | None, weight: str | None) -> dict[str, Any]:
    artifacts = f"/api/v1/jobs/{job_id}/artifacts"
    return {
        "jobId": job_id,
        "kind": "single",
        "templateId": "t1",
        "templateName": "繁殖台帳",
        "documentName": name,
        "confirmedAt": "2026-11-01T00:00:00Z",
        "confirmedRevision": 1,
        "identity": [{"label": "名号", "value": name}],
        "seriesVersion": 1,
        "pages": [{"pageId": "p1", "pageNumber": 1, "imageUrl": f"{artifacts}/page-1.png"}],
        "fields": [
            {
                "fieldId": "f-color",
                "label": "毛色",
                "value": color,
                "status": "readable",
                "pageId": "p1",
                "box": {"x": 10, "y": 20, "width": 30, "height": 40},
                "cropUrl": f"{artifacts}/crop-color.png",
                "choice": True,
                "choiceLabels": ["黒", "黒2", "褐"],
            },
            {
                "fieldId": "f-weight",
                "label": "体重",
                "section": "計測",
                "value": weight,
                "status": "readable",
                "pageId": "p1",
                "cropUrl": f"{artifacts}/crop-weight.png",
            },
        ],
        "tables": [],
        "extraFields": [],
    }


def _summary(document: dict[str, Any], matched: list[str]) -> dict[str, Any]:
    keys = ("jobId", "documentName", "templateId", "templateName", "seriesVersion", "confirmedAt")
    return {
        **{key: document[key] for key in keys},
        "identity": document["identity"],
        "matchedFieldIds": matched,
    }


def _item(document: dict[str, Any], **values: Any) -> dict[str, Any]:
    return {"jobId": document["jobId"], "documentName": document["documentName"], **values}


class FakeApi:
    """文之助の構造化 API のうち、MCP の検索・集計が使うものだけ。"""

    def __init__(self, documents: list[dict[str, Any]]) -> None:
        self.documents = {d["jobId"]: d for d in documents}
        self.listed = list(documents)
        self.search_result: dict[str, Any] = {"items": [], "total": 0, "truncated": False}
        self.aggregation: dict[str, Any] = {}
        self.calls: Counter[str] = Counter()

    def handle(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        if method == "GET" and path.startswith(DOCUMENTS_PATH + "/"):
            self.calls["GET documents/{id}"] += 1
            document = self.documents.get(path.rsplit("/", 1)[1])
            if document is None:
                problem = {"code": "STRUCTURED_DOCUMENT_NOT_FOUND", "message": "見つかりません"}
                return httpx.Response(404, json=problem)
            return httpx.Response(200, json=document)
        if method == "POST" and path == DOCUMENTS_PATH + "/batch":
            self.calls["POST documents/batch"] += 1
            wanted = json.loads(request.content)["jobIds"]
            items = [self.documents[i] for i in wanted if i in self.documents]
            return httpx.Response(200, json={"items": items})
        route = f"{method} {path}"
        self.calls[route] += 1
        if route == "GET /api/v1/templates":
            return httpx.Response(
                200, json=[{"id": "t1", "name": "繁殖台帳", "activeVersionId": "v1"}]
            )
        if route == f"GET {DOCUMENTS_PATH}":
            return httpx.Response(200, json={"items": [_summary(d, []) for d in self.listed]})
        if route == "GET /api/v2/structured/fields":
            return httpx.Response(
                200, json={"items": [{"label": "毛色"}, {"label": "体重", "section": "計測"}]}
            )
        if route == f"POST {DOCUMENTS_PATH}/search":
            return httpx.Response(200, json=self.search_result)
        if route == "POST /api/v2/structured/aggregations":
            return httpx.Response(200, json=self.aggregation)
        return httpx.Response(404, json={"message": f"no route {route}"})

    def document_reads(self) -> int:
        return self.calls["GET documents/{id}"] + self.calls["POST documents/batch"]


@pytest.fixture
def make_client() -> Iterator[Any]:
    opened: list[FuminosukeClient] = []

    def make(api: FakeApi) -> FuminosukeClient:
        client = FuminosukeClient(API, web_url=WEB)
        client._http.close()
        client._http = httpx.Client(base_url=API, transport=httpx.MockTransport(api.handle))
        opened.append(client)
        return client

    yield make
    for client in opened:
        client._http.close()


def _color_evidence(job_id: str, name: str, value: str, stored: str | None) -> dict[str, Any]:
    artifacts = f"{API}/api/v1/jobs/{job_id}/artifacts"
    return {
        "kind": "document",
        "source_id": job_id,
        "label": f"繁殖台帳「{name}」の毛色",
        "location": {
            "template_id": "t1",
            "template_name": "繁殖台帳",
            "document_name": name,
            "field_id": "f-color",
            "field_label": "毛色",
            "section": None,
            "table_id": None,
            "table_title": None,
            "row_number": None,
            "column_id": None,
            "page_id": "p1",
            "box": {"x": 10.0, "y": 20.0, "width": 30.0, "height": 40.0},
            "crop_url": f"{artifacts}/crop-color.png",
            "image_url": f"{artifacts}/page-1.png",
        },
        "value": value,
        "embed_url": f"{WEB}/embed?job={job_id}&field=f-color",
        "stored_value": stored,
        "status": "readable",
    }


def test_search_returns_evidence_of_matched_fields(make_client: Any) -> None:
    first = _document("d1", "はじめ", "黒", "450")
    second = _document("d2", "ふたば", "黒2", "1.200")
    deleted = _document("d3", "みつば", "黒", None)  # 検索の後に消された。
    unmatched = _document("d4", "よつば", "褐", None)
    api = FakeApi([first, second, unmatched])
    api.search_result = {
        "items": [
            _summary(first, ["f-color"]),
            _summary(second, ["f-color"]),
            _summary(deleted, ["f-color"]),
            _summary(unmatched, []),
        ],
        "total": 4,
        "truncated": False,
    }

    result = queries.search(make_client(api), {"templateId": "t1"}, 10)

    assert [d.document_id for d in result.documents] == ["d1", "d2", "d3", "d4"]
    matched = [[m.model_dump() for m in d.matched] for d in result.documents]
    assert matched == [
        [_color_evidence("d1", "はじめ", "黒", None)],
        [_color_evidence("d2", "ふたば", "黒", "黒2")],
        [],
        [],
    ]
    assert result.total == 4
    assert result.summary == "条件に合う確定済みの書類は4件です。"


def _weight_evidence(job_id: str, name: str, value: str) -> dict[str, Any]:
    artifacts = f"{API}/api/v1/jobs/{job_id}/artifacts"
    return {
        "kind": "document",
        "source_id": job_id,
        "label": f"繁殖台帳「{name}」の体重",
        "location": {
            "template_id": "t1",
            "template_name": "繁殖台帳",
            "document_name": name,
            "field_id": "f-weight",
            "field_label": "体重",
            "section": "計測",
            "table_id": None,
            "table_title": None,
            "row_number": None,
            "column_id": None,
            "page_id": "p1",
            "box": None,
            "crop_url": f"{artifacts}/crop-weight.png",
            "image_url": f"{artifacts}/page-1.png",
        },
        "value": value,
        "embed_url": f"{WEB}/embed?job={job_id}&field=f-weight",
        "stored_value": None,
        "status": "readable",
    }


def test_aggregate_returns_evidence_of_each_value(make_client: Any) -> None:
    first = _document("d1", "はじめ", "黒", "450")
    second = _document("d2", "ふたば", "黒2", "1.200")
    deleted = _document("d3", "みつば", "黒", "abc")  # 集計の後に消された。
    api = FakeApi([first, second])
    weight = {"fieldId": "f-weight", "label": "体重", "section": "計測", "pageId": "p1"}
    heavy = _item(second, **weight, value="1.200", number="1200", note="「.」を桁区切りと読んだ")
    api.aggregation = {
        "operation": "max",
        "field": {"label": "体重", "section": "計測"},
        "result": "1200",
        "countUsed": 2,
        "blank": 0,
        "used": [_item(first, **weight, value="450", number="450"), heavy],
        "excluded": [
            _item(deleted, **weight, value="abc", note="数として読めません"),
            # 欄 ID の無い値。書類はあるが、欄は集計の項目から作る。
            _item(second, label="体重", section="計測", pageId="p1", value="-", note="記号"),
        ],
        "at": [heavy],
        "documents": 3,
        "truncated": False,
    }
    template = Candidate("t1", "繁殖台帳", "")

    result = queries.aggregate(
        make_client(api),
        {"templateId": "t1"},
        template,
        None,
        {"label": "体重", "section": "計測"},
        "max",
    )

    heavy_evidence = {
        **_weight_evidence("d2", "ふたば", "1.200"),
        "number": "1200",
        "note": "「.」を桁区切りと読んだ",
    }
    assert [v.model_dump() for v in result.used] == [
        {**_weight_evidence("d1", "はじめ", "450"), "number": "450", "note": None},
        heavy_evidence,
    ]
    assert [v.model_dump() for v in result.at] == [heavy_evidence]
    assert [v.model_dump() for v in result.excluded] == [
        {
            "kind": "document",
            "source_id": "d3",
            "label": "「みつば」の体重",
            "location": {
                "template_id": "",
                "template_name": "",
                "document_name": "みつば",
                "field_id": "f-weight",
                "field_label": "体重",
                "section": "計測",
                "table_id": None,
                "table_title": None,
                "row_number": None,
                "column_id": None,
                "page_id": "p1",
                "box": None,
                "crop_url": None,
                "image_url": None,
            },
            "value": "abc",
            "embed_url": None,
            "stored_value": None,
            "status": "readable",
            "number": None,
            "note": "数として読めません",
        },
        {
            "kind": "document",
            "source_id": "d2",
            "label": "繁殖台帳「ふたば」の体重",
            "location": {
                "template_id": "t1",
                "template_name": "繁殖台帳",
                "document_name": "ふたば",
                "field_id": None,
                "field_label": "体重",
                "section": "計測",
                "table_id": None,
                "table_title": None,
                "row_number": None,
                "column_id": None,
                "page_id": "p1",
                "box": None,
                "crop_url": None,
                "image_url": f"{API}/api/v1/jobs/d2/artifacts/page-1.png",
            },
            "value": "-",
            "embed_url": f"{WEB}/embed?job=d2",
            "stored_value": None,
            "status": "readable",
            "number": None,
            "note": "記号",
        },
    ]
    assert result.result == "1200"
    assert result.count_used == 2


def _many(count: int) -> list[dict[str, Any]]:
    return [_document(f"d{n}", f"牛{n}", "黒", str(400 + n)) for n in range(count)]


def _tool_calls(api: FakeApi) -> int:
    return sum(api.calls.values())


@pytest.mark.parametrize("count", [1, 5, 50])
def test_search_reads_documents_once_whatever_their_number(make_client: Any, count: int) -> None:
    documents = _many(count)
    api = FakeApi(documents)
    api.search_result = {
        "items": [_summary(d, ["f-color"]) for d in documents],
        "total": count,
        "truncated": False,
    }
    client = make_client(api)

    body, _, _ = queries.filter_body(
        client,
        template="繁殖台帳",
        document=None,
        text=None,
        field_equals=[FieldEquals(field="毛色", value="黒")],
        confirmed_from=None,
        confirmed_to=None,
    )
    result = queries.search(client, body, 50)

    assert all(len(d.matched) == 1 for d in result.documents)
    # 一覧・テンプレート・検索・書類をまとめて読む の 4 回。
    assert api.document_reads() == 1
    assert _tool_calls(api) == 4


@pytest.mark.parametrize("count", [1, 5, 50])
def test_aggregate_reads_documents_once_whatever_their_number(make_client: Any, count: int) -> None:
    documents = _many(count)
    api = FakeApi(documents)
    weight = {"fieldId": "f-weight", "label": "体重", "section": "計測", "pageId": "p1"}
    used = [_item(d, **weight, value=d["fields"][1]["value"]) for d in documents]
    api.aggregation = {
        "operation": "max",
        "field": {"label": "体重", "section": "計測"},
        "result": used[-1]["value"],
        "countUsed": count,
        "blank": 0,
        "used": used,
        "excluded": [],
        "at": [used[-1]],
        "documents": count,
        "truncated": False,
    }
    client = make_client(api)

    body, template, document = queries.filter_body(
        client,
        template="繁殖台帳",
        document=None,
        text=None,
        field_equals=None,
        confirmed_from=None,
        confirmed_to=None,
    )
    assert template is not None
    field = queries.selector(client, template.id, "計測 体重", None)
    result = queries.aggregate(client, body, template, document, field, "max")

    assert all(v.location.crop_url for v in result.used)
    # 一覧・テンプレート・欄名・集計・書類をまとめて読む の 5 回。
    assert api.document_reads() == 1
    assert _tool_calls(api) == 5


def test_nothing_is_read_when_no_evidence_is_needed(make_client: Any) -> None:
    documents = _many(3)
    api = FakeApi(documents)
    api.search_result = {
        "items": [_summary(d, []) for d in documents],
        "total": 3,
        "truncated": False,
    }

    queries.search(make_client(api), {"templateId": "t1"}, 10)

    assert api.document_reads() == 0
