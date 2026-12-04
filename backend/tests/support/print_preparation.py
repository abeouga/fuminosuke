from __future__ import annotations

import copy
import hashlib
import math
from io import BytesIO

import pytest
from openpyxl import load_workbook
from PIL import Image

from app.domain.calc_print_grid import MODEL as CALC_MODEL
from app.domain.calc_print_grid import dimension_grid
from app.services import calc_workbook_geometry as calc
from app.services import print_preparation_service as preparation
from app.services.print_layout_service import PrintLayoutService
from app.services.print_layout_source import read_source
from app.services.wsl_workbook_geometry import MODEL
from tests.integration import test_template_print_files as existing
from tests.support.print_layout_api import print_template  # noqa: F401

saved_template = existing.saved_template


REAL_SOURCE = PrintLayoutService._source

# The pinned WSL environment the stubs below report for both import and render.
RUNTIME_ID = "a" * 64
RUNTIME = {"policy": "wsl-squashfs-runtime-v1", "sha256": RUNTIME_ID,
           "mountsReadOnly": True, "filesystem": "squashfs", "kernel": "fixture-kernel"}
FONTS = {"policy": "wsl-font-directory-v1", "fileCount": 2, "totalBytes": 10,
         "sha256": "b" * 64}
WORKER = {"policy": "wsl-worker-source-v1", "sha256": "c" * 64}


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
            {"resolvedFonts": fonts, "fontSource": k["font_source"]},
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
    render = _measure_with_calc_grid(client, monkeypatch, render)
    return version, job, content, url, state, calls, render


def _measure_with_calc_grid(client, monkeypatch, original_render):
    """WSL preparation always measures the Calc print grid in the pinned runtime."""
    original_import = preparation.import_wsl_geometry
    original_dimensions = preparation.dimensions
    monkeypatch.setattr(client.app.state.settings.app, "print_wsl_runtime_id", RUNTIME_ID)

    def environment(report):
        return {**report, "runtimeImage": copy.deepcopy(RUNTIME),
                "fontDirectoryIdentity": copy.deepcopy(FONTS),
                "workerIdentity": copy.deepcopy(WORKER)}

    def imported(data, **kwargs):
        fods, report = original_import(data, **kwargs)
        report = environment({**report, "fodsSha256": hashlib.sha256(fods).hexdigest()})
        if "dimension_request" not in kwargs:
            return fods, report
        request = kwargs["dimension_request"]
        values = measured(fods, request["sheetName"], request["rows"], request["columns"])
        observation = {"policy": "wsl-uno-dimension-v1", "request": copy.deepcopy(request),
                       "sourceSha256": hashlib.sha256(data).hexdigest(),
                       "fodsSha256": report["fodsSha256"]}
        for axis in ("rows", "columns"):
            cumulative, records = 0, []
            hidden = set(values["hidden" + axis.title()])
            for index, twips in enumerate(dimension_grid(
                    values[axis], values["hidden" + axis.title()])["twips"], 1):
                first = (cumulative * 127 + 36) // 72
                cumulative += twips
                records.append([(twips * 127 + 36) // 72,
                                (cumulative * 127 + 36) // 72 - first + 1, index not in hidden])
            observation[axis] = records
        return fods, {**report, "sourceSha256": observation["sourceSha256"],
                      "dimensionObservation": observation}

    def measured(fods, *args):
        result = original_dimensions(fods, *args)
        for axis in ("rows", "columns"):
            values = []
            for value in result[axis]:
                twips = math.floor(value * 20 + .5)
                mm100 = (twips * 127 + 36) // 72
                values.append(((mm100 * 10000 + 1270) // 2540) * 72 / 10000)
            result[axis] = values
        result.update(model=CALC_MODEL, exportPolicy=calc.EXPORT_POLICY,
                      fodsSha256=hashlib.sha256(fods).hexdigest())
        return result

    def rendered(data, **kwargs):
        pdf, images, report = original_render(data, **kwargs)
        return pdf, images, environment(report)

    monkeypatch.setattr(preparation, "import_wsl_geometry", imported)
    monkeypatch.setattr(calc, "dimensions", measured)
    monkeypatch.setattr(preparation, "render_wsl_reference", rendered)
    return rendered
