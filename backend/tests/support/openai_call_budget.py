from decimal import Decimal

from pydantic import SecretStr

from app.core.config import OcrSettings
from app.ocr.openai_provider import (
    _TranscriptionResponse,
)
from app.ocr.transcription_models import (
    TranscriptionBatch,
    TranscriptionItem,
)


def _settings(*, max_calls: int, max_retries: int) -> OcrSettings:
    return OcrSettings(
        provider="openai",
        openai_api_key=SecretStr("test-key"),
        primary_model="primary",
        fallback_model="fallback",
        image_detail="high",
        reasoning_effort="low",
        max_calls_per_job=max_calls,
        max_output_tokens=100,
        timeout_seconds=5,
        max_retries=max_retries,
        prompt_version="test",
        schema_version="2.0",
    )


def _response(
    model: str,
    call_count: int,
    *,
    items: list[TranscriptionItem] | None = None,
) -> _TranscriptionResponse:
    del call_count
    return _TranscriptionResponse(
        batch=TranscriptionBatch(items=items or []),
        model_id=model,
        input_tokens=10,
        output_tokens=20,
        estimated_cost=Decimal("0.0001"),
        request_id="response-id",
        duration_ms=1.0,
    )
