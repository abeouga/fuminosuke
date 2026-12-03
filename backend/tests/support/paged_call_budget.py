from dataclasses import replace

from app.db.models import ProcessingJob
from tests.integration.test_job_pages import accept, execution, pages_case  # noqa: F401
from tests.support.openai_call_budget import _settings
from tests.support.print_layout_api import print_template  # noqa: F401


def accepted_openai_case(case, monkeypatch, maximum):
    service, _, _ = case
    service.settings = replace(service.settings, ocr=_settings(max_calls=maximum, max_retries=1))
    job = accept(case, monkeypatch)
    with service.database.session() as session:
        stored = session.get(ProcessingJob, job.id)
        stored.status = "PROCESSING"
        session.commit()
    return service, job
