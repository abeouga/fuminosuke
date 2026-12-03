import hashlib

import pytest

from app.services.renderer_pdf_strokes import inventory


def paths(edges):
    operations = []
    for start, end in edges:
        operations += [([start[0] * 0.48, 72 - start[1] * 0.48], b"m"),
                       ([end[0] * 0.48, 72 - end[1] * 0.48], b"l")]
    return inventory([*operations, ([], b"S")])


@pytest.fixture
def sample():
    image = b"already-validated-raster-bytes"
    field = {"cellId": "arbitrary-cell", "sourceRange": "B2:C4",
             "rectangle": {"x": 20, "y": 30, "width": 40, "height": 50},
             "bindings": [{"mappingId": "arbitrary-mapping", "targetPath": "fields.x"}]}
    page = {"page": 7, "width": 150, "height": 150, "fields": [field],
            "referenceImage": {"sha256": hashlib.sha256(image).hexdigest()}}
    vector = {"effectiveBox": [0, 0, 72, 72], "userUnit": 1, "rotation": 0,
              "renderedPage": 1, "contentSha256": "a" * 64,
              "strokes": paths([((20, 30), (20, 80)), ((60, 30), (60, 80)),
                                ((20, 30), (60, 30)), ((20, 80), (60, 80))])}
    return page, vector, image
