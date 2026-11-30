from datetime import date

from django.db import transaction
from django.utils import timezone

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.common.infrastructure.models import next_value
from apps.common.roles import Role
from apps.missions.domain import workflow
from apps.questionnaires.application.use_cases import latest_published
from apps.missions.infrastructure.models import (Mission, MissionOrganization, MissionSite, PriorityScale, SiteDependency, SiteStatus,
                                                 Visit, VisitParticipant)


def _default_scale() -> PriorityScale:
    scale = PriorityScale.objects.filter(is_default=True).first()
    if not scale:
        raise DomainError('Aucun barème de priorités par défaut.', 'no_default_scale', status_code=500)
    return scale


def _set_organizations(mission: Mission, organizations: list[dict]):
    mission.organizations.all().delete()
    seen = set()
    for o in organizations:
        key = (o['organization'].pk, o['role'])
        if key not in seen:
            seen.add(key)
            MissionOrganization.objects.create(mission=mission, organization=o['organization'], role=o['role'])


def _next_reference(year: int) -> str:
    return f'MIS-{year}-{next_value(f"mission-{year}"):03d}'


class CreateMissionUseCase:
    @transaction.atomic
    def execute(self, *, organizations=None, actor=None, request=None, **fields) -> Mission:
        fields.setdefault('priority_scale', None)
        fields['priority_scale'] = fields['priority_scale'] or _default_scale()
        if not fields.get('reference'):
            fields['reference'] = _next_reference(fields['start_date'].year)
        mission = Mission.objects.create(**fields)
        _set_organizations(mission, organizations or [])
        audit.record(audit.Action.MISSION_CREATE, actor=actor, request=request, obj=mission, after={'reference': mission.reference})
        return mission


class UpdateMissionUseCase:
    @transaction.atomic
    def execute(self, mission: Mission, *, organizations=None, **fields) -> Mission:
        for k, v in fields.items():
            setattr(mission, k, v)
        mission.save()
        if organizations is not None:
            _set_organizations(mission, organizations)
        return mission


class DuplicateMissionUseCase:
    """Nouvelle campagne : copie la structure (organisations, sites, ingénieurs) sans aucune donnée de visite."""

    @transaction.atomic
    def execute(self, source: Mission, *, start_date: date, end_date: date, object: str | None = None, actor=None, request=None) -> Mission:
        mission = Mission.objects.create(
            reference=_next_reference(start_date.year), object=object or source.object, mandant=source.mandant, insured=source.insured,
            start_date=start_date, end_date=end_date, manager=source.manager, priority_scale=source.priority_scale, parent_mission=source)
        for mo in source.organizations.all():
            MissionOrganization.objects.create(mission=mission, organization=mo.organization, role=mo.role)
        for ms in source.mission_sites.all():
            # Nouvelle campagne : la version du catalogue la plus récente s'applique (les anciens dossiers gardent la leur).
            new = MissionSite.objects.create(mission=mission, site=ms.site, engineer=ms.engineer, selected_in_scope=ms.selected_in_scope,
                                             carried_over_from=ms, questionnaire_version=latest_published() or ms.questionnaire_version)
            new.activity_modules.set(ms.activity_modules.all())
        audit.record(audit.Action.MISSION_CREATE, actor=actor, request=request, obj=mission, after={'reference': mission.reference, 'duplicated_from': source.reference})
        return mission


def _check_engineer(user):
    if user is not None and (user.role != Role.ENGINEER or not user.is_active):
        raise DomainError('La personne affectée doit être un ingénieur terrain actif.', 'invalid_engineer', status_code=400)


class AddSiteToMissionUseCase:
    @transaction.atomic
    def execute(self, mission: Mission, *, site, engineer=None, questionnaire_version=None, activity_modules=(), actor=None, request=None) -> MissionSite:
        if MissionSite.objects.filter(mission=mission, site=site).exists():
            raise DomainError('Ce site fait déjà partie de la mission.', 'site_already_in_mission', status_code=409)
        if not site.is_active:
            raise DomainError('Ce site est désactivé.', 'site_inactive', status_code=400)
        _check_engineer(engineer)
        ms = MissionSite.objects.create(mission=mission, site=site, engineer=engineer,
                                        questionnaire_version=questionnaire_version or latest_published())  # version figée à la création
        ms.activity_modules.set(activity_modules)
        if engineer:
            audit.record(audit.Action.ASSIGN, actor=actor, request=request, obj=ms, after={'engineer': engineer.email})
        return ms


class AssignEngineerUseCase:
    @transaction.atomic
    def execute(self, ms: MissionSite, *, engineer, actor, request=None) -> MissionSite:
        if ms.status in (SiteStatus.VALIDATED, SiteStatus.PUBLISHED):
            raise DomainError('Un dossier validé ne peut plus être réaffecté.', 'site_locked')
        _check_engineer(engineer)
        before = ms.engineer.email if ms.engineer else None
        ms.engineer = engineer
        ms.save(update_fields=['engineer', 'updated_at'])
        audit.record(audit.Action.ASSIGN, actor=actor, request=request, obj=ms, before={'engineer': before}, after={'engineer': engineer.email if engineer else None})
        return ms


class SetQuestionnaireUseCase:
    """Choix du questionnaire (version publiée + modules d'activité) ; figé dès que la visite démarre."""

    @transaction.atomic
    def execute(self, ms: MissionSite, *, version=None, modules=None) -> MissionSite:
        if ms.status != SiteStatus.PREPARATION:
            raise DomainError('Le questionnaire est figé dès le démarrage de la visite.', 'questionnaire_frozen')
        if version is not None:
            if version.status != 'PUBLISHED':
                raise DomainError('Seule une version publiée peut être attribuée à un dossier.', 'version_not_published', status_code=400)
            ms.questionnaire_version = version
            ms.save(update_fields=['questionnaire_version', 'updated_at'])
        if modules is not None:
            ms.activity_modules.set(modules)
        return ms


class RemoveSiteFromMissionUseCase:
    def execute(self, ms: MissionSite):
        if ms.status != SiteStatus.PREPARATION or ms.visits.exists():
            raise DomainError('Seul un dossier encore en préparation et sans visite peut être retiré.', 'site_in_use')
        ms.delete()


class TransitionSiteUseCase:
    @transaction.atomic
    def execute(self, ms: MissionSite, *, target: str, actor, request=None, via_report: bool = False) -> MissionSite:
        is_reviewer = actor.role == Role.REVIEWER and ms.mission.manager_id == actor.id
        if not workflow.can_transition(ms.status, target, is_assigned_engineer=ms.engineer_id == actor.id, is_reviewer=is_reviewer,
                                       can_sign=actor.can_sign_technical_opinion):
            if workflow.required_actor(ms.status, target) is None:
                raise DomainError(f'Transition impossible de « {ms.status} » vers « {target} ».', 'invalid_transition')
            raise DomainError("Vous n'avez pas le droit d'effectuer cette transition.", 'transition_forbidden', status_code=403)
        if target == SiteStatus.PUBLISHED and not via_report:
            raise DomainError("La publication se fait en publiant le rapport du dossier (Rapports › Publier).", 'publish_via_report')
        if target == SiteStatus.IN_PROGRESS and not ms.engineer_id:
            raise DomainError("Affectez un ingénieur avant de démarrer la visite.", 'no_engineer')
        if target == SiteStatus.IN_PROGRESS and not ms.questionnaire_version_id:
            raise DomainError("Aucun questionnaire publié n'est attribué à ce dossier.", 'no_questionnaire')
        before = ms.status
        ms.status = target
        now = timezone.now()
        if target == SiteStatus.SUBMITTED:
            ms.submitted_at = now
        elif target == SiteStatus.VALIDATED:
            ms.validated_at, ms.validated_by = now, actor
        ms.save()
        if target == SiteStatus.IN_PROGRESS:
            from apps.inspections.application.use_cases import generate_controls  # import local : évite le cycle missions ⇄ inspections
            generate_controls(ms)
        act = {SiteStatus.VALIDATED: audit.Action.VALIDATE, SiteStatus.PUBLISHED: audit.Action.PUBLISH}.get(target, audit.Action.TRANSITION)
        audit.record(act, actor=actor, request=request, obj=ms, before={'status': before}, after={'status': target})
        return ms


class CreateVisitUseCase:
    @transaction.atomic
    def execute(self, ms: MissionSite, *, participants=None, **fields) -> Visit:
        if ms.status in (SiteStatus.VALIDATED, SiteStatus.PUBLISHED):
            raise DomainError('Le dossier est validé : ouvrez une nouvelle mission pour une nouvelle visite.', 'site_locked')
        visit = Visit.objects.create(mission_site=ms, is_follow_up=ms.visits.exists(), **fields)
        for p in participants or []:
            VisitParticipant.objects.create(visit=visit, **p)
        return visit


class CreateDependencyUseCase:
    def execute(self, mission: Mission, *, from_site, to_site, **fields) -> SiteDependency:
        in_mission = set(mission.mission_sites.values_list('site_id', flat=True))
        if from_site.pk not in in_mission or to_site.pk not in in_mission:
            raise DomainError('Les deux sites doivent faire partie de la mission.', 'site_not_in_mission', status_code=400)
        return SiteDependency.objects.create(mission=mission, from_site=from_site, to_site=to_site, **fields)
