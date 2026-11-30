from django.db import transaction
from django.utils import timezone

from apps.accounts.application import audit
from apps.business_interruption.application import calc as bcalc
from apps.business_interruption.infrastructure.models import InsuranceMargin, Scenario, ScenarioKind, ScenarioPeriod
from apps.common.exceptions import DomainError
from apps.common.roles import Role
from apps.formulas.application.service import Registry
from apps.missions.application.access import assert_can_contribute, assert_site_manager
from apps.missions.infrastructure.models import Mission, MissionSite

PE_FORMULAS = ['PE_PERIOD', 'SCENARIO_NET_DAMAGE', 'SCENARIO_TOTAL']


def assert_mission_manager(user, mission: Mission):
    """Scénarios communs : réservés au responsable de la mission (ils engagent plusieurs dossiers)."""
    if not (user.role == Role.REVIEWER and mission.manager_id == user.id):
        raise DomainError('Réservé au responsable de la mission.', 'forbidden', status_code=403)


def assert_scenario_editable(user, sc: Scenario):
    if sc.kind == ScenarioKind.COMMON:
        assert_mission_manager(user, sc.mission)
        if sc.sites.filter(status__in=['VALIDATED', 'PUBLISHED']).exists():
            raise DomainError('Un dossier du périmètre est validé : ses données sont figées.', 'site_locked')
    else:
        assert_can_contribute(user, sc.mission_site)


def reset_validation(sc: Scenario):
    if sc.is_validated or sc.validated_total is not None:
        Scenario.objects.filter(pk=sc.pk).update(is_validated=False, validated_total=None, validated_by=None, validated_at=None, validated_formulas={})


class SaveMarginUseCase:
    @transaction.atomic
    def execute(self, *, ms: MissionSite, actor, **fields) -> InsuranceMargin:
        assert_can_contribute(actor, ms)
        m, _ = InsuranceMargin.objects.get_or_create(mission_site=ms)
        if 'base_validated' in fields and fields['base_validated'] != m.base_validated:
            assert_site_manager(actor, ms)                       # la validation de la base appartient au responsable
            m.validated_by, m.validated_at = (actor, timezone.now()) if fields['base_validated'] else (None, None)
        elif m.base_validated and any(k in fields for k in ('ca_reference', 'charges_deductibles', 'adjustments')):
            m.base_validated, m.validated_by, m.validated_at = False, None, None   # base modifiée : à revalider
        for k, v in fields.items():
            setattr(m, k, v)
        m.save()
        return m


class SaveScenarioUseCase:
    @transaction.atomic
    def execute(self, *, actor, instance: Scenario | None = None, mission=None, mission_site=None, sites=None, **fields) -> Scenario:
        if instance is None:
            kind = fields.get('kind', ScenarioKind.MAIN)
            if kind == ScenarioKind.COMMON:
                assert_mission_manager(actor, mission)
            else:
                assert_can_contribute(actor, mission_site)
                mission = mission_site.mission
            instance = Scenario(mission=mission, mission_site=mission_site if kind != ScenarioKind.COMMON else None)
        else:
            assert_scenario_editable(actor, instance)
            fields.pop('kind', None)
        for k, v in fields.items():
            setattr(instance, k, v)
        reset_validation(instance) if instance.pk else None
        instance.is_validated, instance.validated_total = (False, None) if instance.pk else (instance.is_validated, instance.validated_total)
        instance.save()
        if sites is not None:
            if instance.kind != ScenarioKind.COMMON:
                raise DomainError('Le périmètre ne concerne que les scénarios communs.', 'not_common', status_code=400)
            if any(s.mission_id != instance.mission_id for s in sites):
                raise DomainError('Les sites du périmètre doivent appartenir à la mission.', 'site_other_mission', status_code=400)
            instance.sites.set(sites)
        return instance


class SavePeriodUseCase:
    @transaction.atomic
    def execute(self, *, actor, scenario: Scenario, instance: ScenarioPeriod | None = None, **fields) -> ScenarioPeriod:
        assert_scenario_editable(actor, scenario)
        p = instance or ScenarioPeriod(scenario=scenario)
        for k, v in fields.items():
            setattr(p, k, v)
        p.save()
        reset_validation(scenario)
        return p


class DeletePeriodUseCase:
    @transaction.atomic
    def execute(self, *, actor, period: ScenarioPeriod):
        assert_scenario_editable(actor, period.scenario)
        sc = period.scenario
        period.delete()
        reset_validation(sc)


class ValidateScenarioUseCase:
    """Le total ne se valide que si toutes les périodes sont complètes et couvrent l'horizon de reprise."""

    @transaction.atomic
    def execute(self, *, actor, sc: Scenario, request=None) -> Scenario:
        if sc.kind == ScenarioKind.COMMON:
            assert_mission_manager(actor, sc.mission)
        else:
            assert_site_manager(actor, sc.mission_site)
        reg = Registry.load()
        rep = bcalc.scenario_report(reg, sc)
        if not rep['can_validate']:
            raise DomainError('Validation impossible : ' + ' '.join(rep['blockers']), 'scenario_not_validatable', status_code=422, extra={'blockers': rep['blockers']})
        sc.is_validated, sc.validated_total, sc.validated_by, sc.validated_at = True, rep['total']['value'], actor, timezone.now()
        sc.validated_formulas = {code: reg.versions[code].version_no for code in PE_FORMULAS}
        sc.save()
        audit.record(audit.Action.VALIDATE, actor=actor, request=request, obj=sc, after={'scenario': sc.name, 'total': rep['total']['value'], 'formulas': sc.validated_formulas})
        return sc
