import hashlib
import io
from copy import deepcopy

import pytest
from PIL import Image, ImageDraw

from app.services import prepared_reference_geometry as service
from app.services import renderer_glyph_bridge as glyph
from app.services import renderer_vector_bridge as vector
from app.services.prepared_reference_evidence import PreparedReference
from tests.support.reference_vector_measurement import paths
from tests.unit.test_border_probe_diagnostic import fixture as workbook_fixture
from tests.unit.test_renderer_glyph_bridge import evidence as glyph_evidence
from tests.unit.test_renderer_glyph_bridge import reference

reference = reference


EDGES = [((20, 30), (20, 80)), ((60, 30), (60, 80)),
         ((20, 30), (60, 30)), ((20, 80), (60, 80))]


def image_bytes(edges=EDGES, *, red_top=False):
    with Image.new("RGB", (150, 150), "white") as image:
        draw = ImageDraw.Draw(image)
        for edge in edges:
            draw.line(edge, fill="black", width=2)
        if red_top:
            draw.line(EDGES[2], fill="red", width=1)
        out = io.BytesIO()
        image.save(out, "PNG")
        return out.getvalue()


def vector_report(prepared, edges=EDGES):
    manifest = glyph.input_manifest(prepared.pdf, prepared.report)
    report = glyph_evidence(manifest)
    report["codeBundleSha256"] = hashlib.sha256(vector.code_bundle()).hexdigest()
    report["inputSha256"] = hashlib.sha256(glyph._bundle([
        ("reference.pdf", prepared.pdf), ("manifest.json", glyph.canonical_bytes(manifest)),
    ])).hexdigest()
    page = report["glyphs"]["pages"][0]
    page["contentOperations"] = 32
    strokes = paths(edges)
    report["vectors"] = {
        "policy": vector.POLICY, "pdfSha256": prepared.report["pdfSha256"], "pageCount": 1,
        "productionQualified": False, "visibilityVerified": False,
        "segmentCount": len(strokes["segments"]),
        "pages": [{"renderedPage": 1, "contentSha256": page["contentSha256"],
                   "contentOperations": 32, "mediaBox": [0, 0, 72, 72],
                   "cropBox": [0, 0, 72, 72], "effectiveBox": [0, 0, 72, 72],
                   "rotation": 0, "userUnit": 1, "strokes": strokes,
                   "textProgram": {"policy": "wsl-pdf-nonstroke-text-program-v1",
                                   "status": "RECORDED", "programSha256": "a" * 64,
                                   "fontResourcesSha256": "b" * 64, "retainedOperations": 4,
                                   "visibilityVerified": False}}],
    }
    return report


def bind_images(prepared, plan):
    prepared.report.update(sourceSha256=hashlib.sha256(prepared.workbook).hexdigest(),
                           pdfSha256=hashlib.sha256(prepared.pdf).hexdigest(),
                           imageSha256=[hashlib.sha256(i).hexdigest() for i in prepared.images])
    for page, sha in zip(plan["pages"], prepared.report["imageSha256"], strict=True):
        page["referenceImage"]["sha256"] = sha
    prepared.evidence["planSha256"] = service.digest(plan)


@pytest.fixture
def sample(reference):
    pdf, renderer = deepcopy(reference)
    renderer.update(rasterizer="poppler-pdftoppm", dpi=150, imageSizes=[[150, 150]])
    plan = {"sheetName": "Form", "pages": [{
        "page": 7, "range": "A1:B2", "width": 150, "height": 150,
        "referenceImage": {}, "fields": [{
            "cellId": "field-any", "sourceRange": "A1:B1",
            "rectangle": {"x": 20, "y": 30, "width": 40, "height": 50},
            "bindings": [{"mappingId": "mapping-any", "targetPath": "fields.x"}],
        }],
    }]}
    prepared = PreparedReference(workbook_fixture()[0], pdf, [image_bytes()], renderer, {})
    bind_images(prepared, plan)
    return prepared, plan, service.GeometryEvidence(vector_report(prepared))
