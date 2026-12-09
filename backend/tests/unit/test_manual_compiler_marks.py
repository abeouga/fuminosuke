"""Saving a hand-edited layout that turns a box into a choice field."""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass
from typing import Any

import pytest

from app.editing.catalog import Catalog, Target
from app.editing.manual_compiler import ManualCompiler
from app.editing.manual_draft import ManualDraft
from app.editing.registry import TEMPLATE_OPERATIONS
from app.layout_analysis.models import LayoutDefinition


@dataclass
class Body:
    request_id: str
    draft: ManualDraft


def saved_layout(role: str) -> dict[str, Any]:
    cell = {
        "id": "cell_0001",
        "role": role,
        "x": 10,
        "y": 10,
        "width": 120,
        "height": 40,
        "confidence": 1,
        "text": "有・無",
    }
    return LayoutDefinition.model_validate(
        {"canonicalWidth": 400, "canonicalHeight": 300, "cells": [cell]}
    ).model_dump(mode="json", by_alias=True)


def catalog_for(layout: dict[str, Any]) -> Catalog:
    targets = {}
    for cell in layout["cells"]:
        handle = "t_" + hashlib.sha256(cell["id"].encode()).hexdigest()
        targets[handle] = Target(handle, "cell", cell["id"], None, cell["text"])
    state = {
        "kind": "template",
        "layout": layout,
        "documentIdentityFields": [],
        "documentName": None,
    }
    return Catalog(1, "g1", True, {}, targets, state, TEMPLATE_OPERATIONS)


def as_choice_field(layout: dict[str, Any], recognition_mode: str) -> Body:
    desired = copy.deepcopy(layout)
    cell = desired["cells"][0]
    whole = recognition_mode in {"symbol", "checklist"}
    cell["role"] = "mark"
    cell["markSets"] = [
        {
            "id": "set_new",
            "targetPath": "",
            "recognitionMode": recognition_mode,
            "selectionMode": "multiple" if recognition_mode == "checklist" else "single",
            "options": [
                {
                    "id": f"option_{index}",
                    "label": label,
                    "value": label,
                    "x": 0 if whole else 10 + index * 60,
                    "y": 0 if whole else 10,
                    "width": cell["width"] if whole else 50,
                    "height": cell["height"] if whole else 40,
                }
                for index, label in enumerate(("有", "無"))
            ],
        }
    ]
    draft = ManualDraft.model_validate(
        {"layout": desired, "documentIdentityFields": [], "documentName": None}
    )
    return Body("request-1", draft)


@pytest.mark.parametrize("role", ["label", "parent_label", "ignored", "input"])
@pytest.mark.parametrize("recognition_mode", ["automatic", "manual", "symbol", "checklist"])
def test_a_saved_box_of_any_role_can_become_a_choice_field(
    role: str, recognition_mode: str
) -> None:
    layout = saved_layout(role)

    plan, _substitutions, _physical = ManualCompiler().compile(
        catalog_for(layout), as_choice_field(layout, recognition_mode)
    )

    cell = plan.after["layout"]["cells"][0]
    assert cell["role"] == "mark"
    assert [mark["recognitionMode"] for mark in cell["markSets"]] == [recognition_mode]
    assert [option["label"] for option in cell["markSets"][0]["options"]] == ["有", "無"]
