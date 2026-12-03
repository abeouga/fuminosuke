import hashlib
from io import BytesIO

from app.services.paged_workbook import ADAPTER


def binding(coordinate, source_range=None, *, cell_id=None, parts=None):
    return {
        "cellId": cell_id or f"xlsx_{coordinate}",
        "anchorCell": coordinate,
        "sourceRange": source_range or f"{coordinate}:{coordinate}",
        "sourceParts": parts or [],
        "pageId": "arbitrary-page",
        "mappingId": "arbitrary-mapping",
        "targetPath": "fields.any",
    }


def saved(content, bindings, merges=None, *, sheet="帳票", schema=1):
    return {
        "outputAdapter": ADAPTER,
        "sourceWorkbook": {"sha256": hashlib.sha256(content).hexdigest()},
        "spreadsheetOutput": {
            "schemaVersion": schema,
            "sourceSheetName": sheet,
            "cells": [{"id": b["cellId"]} for b in bindings],
            "cellMerges": merges or [],
        },
    }


def workbook_bytes(book):
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
