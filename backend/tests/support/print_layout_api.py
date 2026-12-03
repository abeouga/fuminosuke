from __future__ import annotations

import copy

import pytest
import yaml

from app.db.models import ProcessingJob, TemplateVersion
from app.domain.template_config import FieldMappingConfig, parse_template_config
from app.services.spreadsheet_template_import_service import SpreadsheetTemplateImportService
from tests.unit.test_print_layout import workbook_bytes


@pytest.fixture
def print_template(client, monkeypatch):
    def render(self, content, **kwargs):
        _, _, _, image = self._parse_workbook(content)
        return b"stub PDF (not used for page rendering)", image, 1

    monkeypatch.setattr(SpreadsheetTemplateImportService, "_render_workbook_preview", render)
    content = workbook_bytes()
    response = client.post(
        "/api/v1/spreadsheet-template-jobs",
        data={"name": "改ページ検証"},
        files={
            "file": (
                "source.xlsx",
                content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["jobId"]
    with client.app.state.database.session() as session:
        job = session.get(ProcessingJob, job_id)
        version = session.get(TemplateVersion, job.template_version_id)
        config = parse_template_config(
            client.app.state.storage.read_bytes(version.config_relative_path).decode("utf-8")
        )
        cell = next(c for c in version.layout_json["cells"] if c["id"] == "xlsx_C32")
        config = config.model_copy(
            update={
                "field_mappings": [
                    FieldMappingConfig(
                        mapping_id="layout_xlsx_C32",
                        target_path="fields.unifiedEarTag",
                        label="識別番号",
                        **{k: cell[k] for k in ("x", "y", "width", "height")},
                    )
                ]
            }
        )
        client.app.state.storage.write_text(
            version.config_relative_path,
            yaml.safe_dump(config.model_dump(mode="json", by_alias=True), allow_unicode=True),
        )
        return version.id, job_id, content, copy.deepcopy(version.layout_json)


def body(state, breaks=None):
    return {"baseRevision": state["revision"], "breakAfterRows": [31] if breaks is None else breaks}
