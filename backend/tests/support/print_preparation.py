from __future__ import annotations

import copy
import math
from io import BytesIO

import pytest
from openpyxl import load_workbook
from PIL import Image

from app.services import print_preparation_service as preparation
from app.services.print_layout_service import PrintLayoutService
from app.services.print_layout_source import read_source
from app.services.wsl_workbook_geometry import MODEL
from tests.integration import test_template_print_files as existing
from tests.support.print_layout_api import print_template  # noqa: F401

saved_template = existing.saved_template


REAL_SOURCE = PrintLayoutService._source


@pytest.fixture
def prepared_fixture(client, saved_template, monkeypatch):
    version, job, content, url, state = saved_template
    monkeypatch.setattr(PrintLayoutService, "_source", REAL_SOURCE)
    monkeypatch.setattr(client.app.state.settings.app, "print_pdf_renderer", "wsl")
    source = read_source(content, "帳票", {"cells": []})
    geometry = {
        "model": MODEL,
        "unit": "pt",
        "hiddenRows": [],
        "hiddenColumns": [],
        "columns": [10.0]
        + [
            next(c["width"] for c in source["cells"] if c["startCol"] == column == c["endCol"])
            for column in range(2, 5)
        ],
        "rows": [15.0]
        + [
            b["y"] - a["y"]
            for a, b in zip(source["rowBoundaries"], source["rowBoundaries"][1:], strict=False)
        ],
    }
    fonts = [{"requestedFamily": "Fixture", "resolvedFamily": "Fixture"}]
    monkeypatch.setattr(
        preparation,
        "import_wsl_geometry",
        lambda *a, **k: (
            b"fixture FODS; real parser/renderer tested separately",
            {"resolvedFonts": fonts},
        ),
    )
    monkeypatch.setattr(preparation, "dimensions", lambda *a: copy.deepcopy(geometry))
    calls = []

    def render(data, **kwargs):
        book = load_workbook(BytesIO(data))
        count = len(book.active.row_breaks.brk) + 1
        width, height = math.ceil(210 * 150 / 25.4), math.ceil(297 * 150 / 25.4)
        output = BytesIO()
        Image.new("RGB", (width, height), "white").save(output, format="PNG")
        images = [output.getvalue()] * count
        pdf = b"%PDF-fixture; native PDF generation tested by WSL integration"
        calls.append(data)
        return (
            pdf,
            images,
            {
                "resolvedFonts": fonts,
                "pageCount": count,
                "sizes": [[210 * 72 / 25.4, 297 * 72 / 25.4]] * count,
                "imageSizes": [[width, height]] * count,
            },
        )

    monkeypatch.setattr(preparation, "render_wsl_reference", render)
    return version, job, content, url, state, calls, render
