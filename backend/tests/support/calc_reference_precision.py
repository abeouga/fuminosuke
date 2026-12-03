from copy import deepcopy
from fractions import Fraction

import pytest

from app.domain.calc_print_grid import MODEL


@pytest.fixture
def sample():
    # twip 72 -> mm100 127; twip 144 -> mm100 254. Margin 10 mm ->
    # twip 567 -> Calc frame origin 999 mm100 at 100%, without centering.
    field = {"cellId": "merged-arbitrary", "sourceRange": "B3:C3",
             "startRow": 3, "endRow": 3, "startCol": 2, "endCol": 3,
             "rectangle": {"x": 66, "y": 74, "width": 15, "height": 15},
             "bindings": [{"mappingId": "mapping-arbitrary", "sourceRegionId": "region-a",
                           "targetPath": "fields.any"}]}
    page = {"page": 7, "sheetName": "Form", "startRow": 2, "endRow": 3,
            "startCol": 1, "endCol": 3, "fields": [field]}
    plan = {"geometryModelVersion": MODEL, "dpi": 150, "sheetName": "Form",
            "commonScale": 1.0, "paperSize": "A4", "orientation": "portrait",
            "margins": dict.fromkeys(("left", "right", "top", "bottom"), 10),
            "horizontalCentering": False, "verticalCentering": False,
            "geometryEvidence": {"columns": [3.6] * 3, "rows": [7.2] * 3,
                                 "hiddenColumns": [], "hiddenRows": []},
            "pages": [page]}
    height = Fraction(8000009, 10000)
    box = [0, 0, 600, float(height)]
    vector = {"renderedPage": 1, "rotation": 0, "userUnit": 1,
              "mediaBox": box, "cropBox": box, "effectiveBox": box}
    # Independently calculated integer PDF command coordinates.
    pts = [Fraction(31918, 1000), Fraction(39118, 1000),
           height - Fraction(764482, 1000), height - Fraction(757282, 1000)]
    observation = {"page": 7, "fields": [{
        **{k: deepcopy(field[k]) for k in ("cellId", "sourceRange", "bindings")},
        "edges": [{"status": "OBSERVED", "positionPx": float(p * 150 / 72)} for p in pts],
    }]}
    return plan, page, vector, observation
