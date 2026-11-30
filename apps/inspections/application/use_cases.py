from django.db import transaction
from django.utils import timezone

from apps.accounts.application import audit
from apps.common.exceptions import ConflictError, DomainError
from apps.inspections.domain import completeness as dom
from apps.inspections.infrastructure.models import Control, Measurement, Zone
from apps.missions.application.access import can_edit_mission_site
from apps.missions.application.questions import applicable_questions
from apps.missions.infrastructure.models import MissionSite, SiteStatus

EDITABLE_STATES = (SiteStatus.IN_PROGRESS, SiteStatus.TO_COMPLETE)
EDITABLE_FIELDS = ('zone', 'asset_ref', 'verification_mode', 'rating', 'na_reason', 'finding', 'priority', 'assessed_on', 'visit')


def assert_can_edit(user, ms: MissionSite):
    """Saisie réservée à l'ingénieur affecté (ou au responsable) et tant que le dossier n'est ni soumis ni validé."""
    if not can_edit_mission_site(user, ms):
        raise DomainError("Seul l'ingénieur affecté ou le responsable de la mission peut saisir ce dossier.", 'forbidden', status_code=403)
    if ms.status not in EDITABLE_STATES:
        raise DomainError("Le dossier n'est pas en cours de saisie.", 'site_locked')


def generate_controls(ms: MissionSite) -> int:
    """Crée un contrôle « Non vérifié » par question applicable (idempotent) — valeur initiale du classeur."""
    have = set(Control.objects.filter(mission_site=ms, zone__isnull=True).values_list('question_id', flat=True))
    new = [Control(mission_site=ms, question=q) for q in applicable_questions(ms) if q.pk not in have]
    Control.objects.bulk_create(new)
    return len(new)


def evaluate_control(c: Control) -> dom.Completeness:
    ms = list(c.measurements.all())
    action_count = len([a for a in c.actions.all() if a.status != 'CANCELLED'])  # une action annulée ne couvre plus le constat
    return dom.evaluate(
        rating=c.rating, verification_mode=c.verification_mode, finding=c.finding, evidence_count=len(c.evidences.all()),   # tolère le prefetch : pas de requête par contrôle
         assessed_on=c.assessed_on,
        has_engineer=bool(c.engineer_id), na_reason=c.na_reason, priority=c.priority, action_count=action_count,
        test_measurement_ok=any(m.measured_value is not None and m.unit and m.instrument_ref for m in ms))


class UpdateControlUseCase:
    @transaction.atomic
    def execute(self, control_id, *, version: int, actor, data: dict, request=None) -> Control:
        c = Control.objects.select_for_update().select_related('mission_site__mission', 'question').get(pk=control_id)
        assert_can_edit(actor, c.mission_site)
        if version != c.version:
            raise ConflictError(extra={'current_version': c.version})
        mode = data.get('verification_mode', c.verification_mode)
        allowed = c.question.allowed_modes
        if mode and allowed and mode not in allowed:
            raise DomainError('Mode de vérification non prévu pour cette question.', 'mode_not_allowed', status_code=400)
        zone = data.get('zone', c.zone)
        if zone and zone.mission_site_id != c.mission_site_id:
            raise DomainError('Cette zone appartient à un autre dossier.', 'zone_other_site', status_code=400)
        before = {'rating': c.rating, 'priority': c.priority}
        for k in EDITABLE_FIELDS:
            if k in data:
                setattr(c, k, data[k])
        if c.rating != dom.NOT_VERIFIED:
            c.assessed_on = c.assessed_on or timezone.localdate()
            c.engineer = c.engineer or actor
        c.version += 1
        c.save()
        after = {'rating': c.rating, 'priority': c.priority}
        if before != after:
            audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=c, before=before, after=after)
        return c


class CreateControlUseCase:
    """Contrôle supplémentaire pour une zone ou un actif précis."""

    @transaction.atomic
    def execute(self, *, mission_site: MissionSite, question, zone, actor) -> Control:
        assert_can_edit(actor, mission_site)
        if question.version_id != mission_site.questionnaire_version_id:
            raise DomainError("Cette question n'appartient pas au questionnaire du dossier.", 'question_not_in_dossier', status_code=400)
        if zone is not None and zone.mission_site_id != mission_site.pk:
            raise DomainError('Cette zone appartient à un autre dossier.', 'zone_other_site', status_code=400)
        if Control.objects.filter(mission_site=mission_site, question=question, zone=zone).exists():
            raise DomainError('Ce contrôle existe déjà pour cette zone.', 'control_exists', status_code=409)
        return Control.objects.create(mission_site=mission_site, question=question, zone=zone)


class SaveMeasurementUseCase:
    @transaction.atomic
    def execute(self, *, control: Control, actor, instance: Measurement | None = None, **fields) -> Measurement:
        assert_can_edit(actor, control.mission_site)
        if instance is None:
            instance = Measurement(control=control)
        for k, v in fields.items():
            setattr(instance, k, v)
        instance.save()
        return instance


class SaveZoneUseCase:
    def execute(self, *, mission_site: MissionSite, actor, instance: Zone | None = None, **fields) -> Zone:
        if not can_edit_mission_site(actor, mission_site):
            raise DomainError("Seul l'ingénieur affecté ou le responsable peut gérer les zones.", 'forbidden', status_code=403)
        if instance is None:
            if Zone.objects.filter(mission_site=mission_site, name__iexact=fields['name']).exists():
                raise DomainError('Cette zone existe déjà.', 'zone_exists', status_code=409)
            instance = Zone(mission_site=mission_site)
        for k, v in fields.items():
            setattr(instance, k, v)
        instance.save()
        return instance
