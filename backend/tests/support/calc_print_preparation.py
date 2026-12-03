import copy
import hashlib
import math

import pytest

from app.domain.calc_print_grid import MODEL, dimension_grid
from app.services import calc_workbook_geometry as calc
from app.services import print_preparation_service as preparation
from tests.integration import test_pinned_print_preparation as pinned

prepared_fixture = pinned.prepared_fixture


print_template = pinned.print_template


saved_template = pinned.saved_template


@pytest.fixture
def calc_fixture(client, prepared_fixture, monkeypatch):
    _, _, _, _, _, _, original_render = prepared_fixture
    original_import = preparation.import_wsl_geometry
    original_dimensions = preparation.dimensions
    monkeypatch.setattr(client.app.state.settings.app, "print_wsl_runtime_id", pinned.RUNTIME_ID)

    def environment(report):
        return {**report, "runtimeImage": copy.deepcopy(pinned.RUNTIME),
                "fontDirectoryIdentity": copy.deepcopy(pinned.FONTS),
                "workerIdentity": copy.deepcopy(pinned.WORKER)}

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
        result.update(model=MODEL, exportPolicy=calc.EXPORT_POLICY,
                      fodsSha256=hashlib.sha256(fods).hexdigest())
        return result

    def rendered(data, **kwargs):
        pdf, images, report = original_render(data, **kwargs)
        return pdf, images, environment(report)

    monkeypatch.setattr(preparation, "import_wsl_geometry", imported)
    monkeypatch.setattr(calc, "dimensions", measured)
    monkeypatch.setattr(preparation, "render_wsl_reference", rendered)
    return prepared_fixture
