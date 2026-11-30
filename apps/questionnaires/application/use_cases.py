from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.questionnaires.infrastructure.models import Question, QuestionnaireVersion, VersionStatus


def latest_published() -> QuestionnaireVersion | None:
    return QuestionnaireVersion.objects.filter(status=VersionStatus.PUBLISHED).order_by('-version_no').first()


def ensure_editable(version: QuestionnaireVersion):
    if version.status != VersionStatus.DRAFT:
        raise DomainError('Cette version est publiée et ne peut plus être modifiée. Créez un nouveau brouillon.', 'version_locked', status_code=409)


def _next_no() -> int:
    return (QuestionnaireVersion.objects.aggregate(m=Max('version_no'))['m'] or 0) + 1


class CreateVersionUseCase:
    """Nouveau brouillon, éventuellement copié depuis une version existante (questions comprises)."""

    @transaction.atomic
    def execute(self, *, name: str, notes: str = '', copy_from: QuestionnaireVersion | None = None) -> QuestionnaireVersion:
        v = QuestionnaireVersion.objects.create(name=name, notes=notes, version_no=_next_no())
        if copy_from:
            Question.objects.bulk_create([
                Question(version=v, code=q.code, theme=q.theme, module=q.module, label=q.label, guidance=q.guidance,
                         expected_checks=q.expected_checks, allowed_modes=q.allowed_modes, order=q.order, is_required=q.is_required)
                for q in copy_from.questions.all()])
        return v


class PublishVersionUseCase:
    @transaction.atomic
    def execute(self, version: QuestionnaireVersion, *, actor=None, request=None) -> QuestionnaireVersion:
        ensure_editable(version)
        if not version.questions.exists():
            raise DomainError('Impossible de publier une version sans question.', 'empty_version', status_code=422)
        version.status = VersionStatus.PUBLISHED
        version.published_at = timezone.now()
        version.save(update_fields=['status', 'published_at', 'updated_at'])
        audit.record(audit.Action.PUBLISH, actor=actor, request=request, obj=version, after={'version_no': version.version_no})
        return version


class ArchiveVersionUseCase:
    def execute(self, version: QuestionnaireVersion) -> QuestionnaireVersion:
        if version.status != VersionStatus.PUBLISHED:
            raise DomainError('Seule une version publiée peut être archivée.', 'invalid_state', status_code=422)
        version.status = VersionStatus.ARCHIVED
        version.save(update_fields=['status', 'updated_at'])
        return version
