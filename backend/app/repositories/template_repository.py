from __future__ import annotations

import unicodedata
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, or_, select, tuple_, update
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.models import (
    DocumentTemplateMove,
    OutputLayoutTemplateRevision,
    ProcessingJob,
    Template,
    TemplateCandidateBinding,
    TemplateCandidateSet,
    TemplateDefinitionRevision,
    TemplateDisplayName,
    TemplateDocumentName,
    TemplateFieldHint,
    TemplateFieldIdentity,
    TemplateFieldMemory,
    TemplateItemJoin,
    TemplateLogicalField,
    TemplatePackageIdentity,
    TemplatePackageInstallation,
    TemplateTrash,
    TemplateVersion,
)
from app.db.mutation_models import TemplateAuthoringRevision
from app.domain.enums import JobStatus, TemplateMode, TemplateVersionStatus
from app.domain.template_quality import (
    has_approved_generic_definition,
    has_full_image_boundary_fallback,
)

if TYPE_CHECKING:
    from app.services.reference_qualification_service import ReferenceQualificationService


def delete_template_version_rows(session: Session, version: TemplateVersion) -> None:
    """Delete a template version and the rows kept for it, children first. The caller commits.

    Deleted with the version: its field identities, definition revisions, output layouts,
    editing revisions, and the package installation that made it.
    Emptied, not deleted: the version of jobs read or prepared with it.
    The template's active version must not point at it any more.
    """
    session.execute(
        update(ProcessingJob)
        .where(ProcessingJob.template_version_id == version.id)
        .values(template_version_id=None)
    )
    for child in (
        TemplateFieldIdentity,
        TemplateDefinitionRevision,
        OutputLayoutTemplateRevision,
        TemplateAuthoringRevision,
    ):
        session.execute(delete(child).where(child.template_version_id == version.id))
    session.execute(
        delete(TemplatePackageInstallation).where(
            TemplatePackageInstallation.local_template_version_id == version.id
        )
    )
    session.delete(version)
    session.flush()


def delete_template_rows(session: Session, template: Template) -> None:
    """Delete a template with its versions and settings, children first. The caller commits.

    Deleted with the template: every version (see delete_template_version_rows); its reading
    candidates and their bindings, display names, document name rule, item joins, reading
    settings, learned writing rules and logical fields; its trash entry; the moves of
    documents to it (they go back under their own template); its package identity with the
    package's installations.
    """
    template.active_version_id = None
    session.flush()
    versions = session.scalars(
        select(TemplateVersion).where(TemplateVersion.template_id == template.id)
    ).all()
    for version in versions:
        delete_template_version_rows(session, version)
    candidate_sets = select(TemplateCandidateSet.id).where(
        TemplateCandidateSet.template_id == template.id
    )
    session.execute(
        delete(TemplateCandidateBinding).where(
            or_(
                TemplateCandidateBinding.template_id == template.id,
                TemplateCandidateBinding.candidate_set_id.in_(candidate_sets),
            )
        )
    )
    package = select(TemplatePackageIdentity.publisher_id, TemplatePackageIdentity.package_id)
    session.execute(
        delete(TemplatePackageInstallation).where(
            or_(
                TemplatePackageInstallation.local_template_id == template.id,
                tuple_(
                    TemplatePackageInstallation.publisher_id,
                    TemplatePackageInstallation.package_id,
                ).in_(package.where(TemplatePackageIdentity.local_template_id == template.id)),
            )
        )
    )
    session.execute(
        delete(TemplatePackageIdentity).where(
            TemplatePackageIdentity.local_template_id == template.id
        )
    )
    for child in (
        TemplateCandidateSet,
        TemplateDisplayName,
        TemplateDocumentName,
        TemplateItemJoin,
        TemplateFieldHint,
        TemplateFieldMemory,
        TemplateLogicalField,
        TemplateTrash,
        DocumentTemplateMove,
    ):
        session.execute(delete(child).where(child.template_id == template.id))
    session.delete(template)
    session.flush()


class TemplateRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def create_template(self, *, name: str, document_type: str) -> Template:
        if self.name_exists(name):
            raise self._name_conflict()
        template = Template(name=name, document_type=document_type)
        self._session.add(template)
        self._session.commit()
        self._session.refresh(template)
        return template

    def create_version(
        self,
        *,
        template_id: str,
        mode: TemplateMode,
        canonical_width: int,
        canonical_height: int,
        source_job_id: str,
        clean_template_artifact_id: str,
        mask_artifact_id: str | None,
        config_relative_path: str,
        quality: dict[str, Any],
        layout: dict[str, Any],
    ) -> TemplateVersion:
        maximum = self._session.scalar(
            select(func.max(TemplateVersion.version_number)).where(
                TemplateVersion.template_id == template_id
            )
        )
        version = TemplateVersion(
            template_id=template_id,
            version_number=(maximum or 0) + 1,
            mode=mode.value,
            status=TemplateVersionStatus.DRAFT.value,
            canonical_width=canonical_width,
            canonical_height=canonical_height,
            source_job_id=source_job_id,
            clean_template_artifact_id=clean_template_artifact_id,
            mask_artifact_id=mask_artifact_id,
            config_relative_path=config_relative_path,
            quality_json=quality,
            layout_json=layout,
        )
        self._session.add(version)
        # The caller adds the detected layout before committing so a template
        # version can never become visible in a half-initialized state.
        self._session.flush()
        self._session.refresh(version)
        return version

    def list_templates(self) -> list[Template]:
        statement = (
            select(Template)
            .where(Template.archived_at.is_(None))
            .order_by(Template.created_at.desc())
        )
        return list(self._session.scalars(statement))

    def name_exists(self, name: str, *, exclude_template_id: str | None = None) -> bool:
        normalized = self.normalize_name(name)
        statement = select(Template).where(Template.archived_at.is_(None))
        if exclude_template_id is not None:
            statement = statement.where(Template.id != exclude_template_id)
        return any(
            self.normalize_name(template.name) == normalized
            for template in self._session.scalars(statement)
        )

    @staticmethod
    def normalize_name(name: str) -> str:
        return unicodedata.normalize("NFKC", name).strip().casefold()

    def get_template(self, template_id: str) -> Template | None:
        return self._session.get(Template, template_id)

    def list_versions(self, template_id: str) -> list[TemplateVersion]:
        statement = (
            select(TemplateVersion)
            .where(TemplateVersion.template_id == template_id)
            .order_by(TemplateVersion.version_number.desc())
        )
        return list(self._session.scalars(statement))

    def get_version(self, version_id: str) -> TemplateVersion | None:
        return self._session.get(TemplateVersion, version_id)

    def approve(
        self,
        version_id: str,
        *,
        expected_revision: str | None = None,
        qualification_service: ReferenceQualificationService | None = None,
    ) -> TemplateVersion:
        from app.services.template_mutation import begin_immediate, template_mutation_lock

        with template_mutation_lock():
            begin_immediate(self._session)
            return self._approve_locked(
                version_id,
                expected_revision=expected_revision,
                qualification_service=qualification_service,
            )

    def _approve_locked(
        self,
        version_id: str,
        *,
        expected_revision: str | None = None,
        qualification_service: ReferenceQualificationService | None = None,
    ) -> TemplateVersion:
        from app.domain.print_layout import require_image_ocr

        version = self.get_version(version_id)
        if version is None:
            raise self._not_found()
        if version.status != TemplateVersionStatus.DRAFT.value:
            raise self._invalid_state("編集中のテンプレートだけを反映できます。")
        paged = version.quality_json.get("printLayout") is not None
        if paged:
            # Older callers cannot accidentally activate a paged version.  The
            # API supplies both the client's exact revision and the paged
            # qualification validator; the validator performs the full current evidence read
            # inside this transaction.
            if qualification_service is None or expected_revision is None:
                require_image_ocr(version.quality_json)
                raise RuntimeError("Paged approval guard did not reject an incomplete caller")
            from app.services.candidate_readiness_service import require_for_use

            require_for_use(
                qualification_service,
                self._session,
                version,
                expected_revision,
            )
        else:
            require_image_ocr(version.quality_json)
        from app.services.layout_service import LayoutService

        LayoutService.require_valid_saved_mapping_layout(version)
        if version.quality_json.get("layoutVerificationInProgress"):
            raise self._invalid_state("読み取り確認の完了後に承認してください。")
        source_job = self._session.get(ProcessingJob, version.source_job_id)
        if source_job is None or source_job.status != JobStatus.REVIEW_REQUIRED.value:
            raise self._invalid_state("元ジョブがREVIEW_REQUIREDではありません。")
        if not version.clean_template_artifact_id or not version.quality_json:
            raise self._invalid_state("必須生成物または品質情報が不足しています。")
        is_spreadsheet_template = version.mode == TemplateMode.SPREADSHEET_TEMPLATE.value
        if (
            not is_spreadsheet_template
            and has_full_image_boundary_fallback(version.quality_json)
        ):
            raise AppError(
                status=409,
                code="TEMPLATE_DOCUMENT_BOUNDARY_NOT_VERIFIED",
                title="Template document boundary must be detected",
                detail=(
                    "帳票外形の検出に失敗して画像全体を使用したテンプレートは有効化できません。"
                    "帳票全体が写る画像でテンプレートを作り直してください。"
                ),
            )
        relations = version.layout_json.get("relations")
        generic_approved = has_approved_generic_definition(version.quality_json)
        spreadsheet_layout_ready = (
            is_spreadsheet_template
            and version.quality_json.get("layoutVerified") is True
            and version.quality_json.get("layoutVerificationDetector") == "xlsx-structure"
            and int(version.quality_json.get("fieldMappingCount") or 0) > 0
        )
        required_layout_ready = (
            spreadsheet_layout_ready
            if is_spreadsheet_template
            else version.quality_json.get("layoutFinalized") is True
        )
        if not paged and not generic_approved and (
            not isinstance(relations, list)
            or not relations
            or not required_layout_ready
            or version.quality_json.get("layoutVerified") is not True
        ):
            raise self._invalid_state(
                "意味づけとXLSXセル構造を確定してから承認してください。"
                if is_spreadsheet_template
                else "意味づけを保存し、OpenCVによる記入欄の再検出を完了してから承認してください。"
            )
        template = self.get_template(version.template_id)
        if template is None:
            raise self._not_found()
        parent_id = version.quality_json.get("forkParentVersionId")
        if parent_id and parent_id != template.active_version_id:
            raise self._invalid_state(
                "編集中に使用中のテンプレートが変更されました。一覧から開き直してください。"
            )
        if template.active_version_id:
            previous = self.get_version(template.active_version_id)
            if previous is not None:
                previous.status = TemplateVersionStatus.ARCHIVED.value
        now = datetime.now(UTC)
        version.status = TemplateVersionStatus.ACTIVE.value
        version.approved_at = now
        template.active_version_id = version.id
        template.updated_at = now
        source_job.status = JobStatus.CONFIRMED.value
        source_job.confirmed_at = now
        self._session.commit()
        self._session.refresh(version)
        return version

    def reject(self, version_id: str) -> TemplateVersion:
        from app.services.template_mutation import begin_immediate, template_mutation_lock

        with template_mutation_lock():
            begin_immediate(self._session)
            return self._reject_locked(version_id)

    def _reject_locked(self, version_id: str) -> TemplateVersion:
        version = self.get_version(version_id)
        if version is None:
            raise self._not_found()
        if version.status != TemplateVersionStatus.DRAFT.value:
            raise self._invalid_state("編集中のテンプレートだけを破棄できます。")
        # Discarding is 「変更を取り消す」: it drops the edits to a template in use, never the
        # template itself. A template that was never put to use has nothing to go back to.
        template = self.get_template(version.template_id)
        active = template.active_version_id if template else None
        if not active or active == version.id:
            raise self._invalid_state(
                "まだ作成していないテンプレートは、変更を取り消せません。不要ならテンプレートを削除してください。"
            )
        version.status = TemplateVersionStatus.REJECTED.value
        version.rejected_at = datetime.now(UTC)
        source_job = self._session.get(ProcessingJob, version.source_job_id)
        if source_job and source_job.status == JobStatus.REVIEW_REQUIRED.value:
            source_job.status = JobStatus.CANCELLED.value
        self._session.commit()
        self._session.refresh(version)
        return version

    @staticmethod
    def _not_found() -> AppError:
        return AppError(
            status=404,
            code="TEMPLATE_NOT_FOUND",
            title="Template not found",
            detail="指定されたテンプレートが見つかりません。",
        )

    @staticmethod
    def _invalid_state(detail: str) -> AppError:
        return AppError(
            status=409,
            code="INVALID_STATE_TRANSITION",
            title="Invalid template state",
            detail=detail,
        )

    @staticmethod
    def _name_conflict() -> AppError:
        return AppError(
            status=409,
            code="TEMPLATE_NAME_CONFLICT",
            title="Template name already exists",
            detail="同じ名前のテンプレートが既にあります。区別できる名前を指定してください。",
        )
