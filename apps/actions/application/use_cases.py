from datetime import date

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from apps.accounts.application import audit
from apps.actions.domain import rules
from apps.actions.infrastructure.models import Action, ActionPostponement, ActionPriorityDecision, ActionStatus
from apps.common.exceptions import DomainError
from apps.common.infrastructure.models import next_value
from apps.inspections.infrastructure.models import Control
from apps.common.roles import Role
from apps.missions.infrastructure.models import MissionSite, PriorityScaleLevel

ENGINEER_FIELDS = {'expected_result', 'responsible', 'priority', 'budget_fcfa', 'obstacle', 'controls', 'p1_measure', 'p1_recipient', 'p1_notified_at'}
MANAGER_FIELDS = ENGINEER_FIELDS | {'agreed_due', 'issued_on', 'reviewed_on'}


def today() -> date:
    return timezone.localdate()


def target_days_for(mission, priority: str) -> int:
    lvl = PriorityScaleLevel.objects.filter(scale_id=mission.priority_scale_id, priority=priority).first()
    return lvl.target_days if lvl else rules.DEFAULT_TARGET_DAYS[priority]


def is_manager(user, ms: MissionSite) -> bool:
    """Relecteur responsable de la mission. L'administrateur du cabinet n'est pas vérificateur : il lit mais ne tranche pas."""
    return user.role == Role.REVIEWER and ms.mission.manager_id == user.id


def assert_can_propose(user, ms: MissionSite):
    """Proposer / compléter : responsable de la mission (toujours) ou ingénieur affecté tant que la visite est ouverte."""
    if is_manager(user, ms):
        return
    if ms.engineer_id == user.id:
        if ms.status in ('IN_PROGRESS', 'TO_COMPLETE'):
            return
        raise DomainError("Le dossier n'est plus ouvert à la saisie : les actions sont gérées par le responsable.", 'site_locked')
    raise DomainError("Seul l'ingénieur affecté ou le responsable de la mission peut gérer les actions de ce dossier.", 'forbidden', status_code=403)


def assert_manager(user, ms: MissionSite):
    if not is_manager(user, ms):
        raise DomainError('Réservé au responsable de la mission.', 'forbidden', status_code=403)


def _check_controls(ms: MissionSite, controls) -> list[Control]:
    controls = list(controls)
    if any(c.mission_site_id != ms.pk for c in controls):
        raise DomainError("Une action ne peut concerner que des constats du même dossier.", 'control_other_site', status_code=400)
    return controls


def proposed_priority(action: Action) -> str | None:
    return rules.most_urgent(c.priority for c in action.controls.all())


def _notify_p1(action: Action, actor, request):
    mgr = action.mission_site.mission.manager
    audit.record(audit.Action.TRANSITION, actor=actor, request=request, obj=action, after={'alert': 'P1', 'code': action.code})
    send_mail(f'ALERTE P1 — {action.mission_site.site.name} ({action.code})',
              f"Action P1 créée sur « {action.mission_site.site.name} » (mission {action.mission_site.mission.reference}).\n"
              f"Résultat attendu : {action.expected_result}\nÉchéance : jour même ({action.target_due:%d/%m/%Y}).\n"
              f"Mesure conservatoire consignée : {'oui' if action.p1_measure else 'NON'}.\nLien : {settings.FRONTEND_URL}/actions?priority=P1",
              settings.DEFAULT_FROM_EMAIL, [mgr.email], fail_silently=True)


class CreateActionUseCase:
    @transaction.atomic
    def execute(self, *, actor, ms: MissionSite, controls=(), request=None, **data) -> Action:
        assert_can_propose(actor, ms)
        controls = _check_controls(ms, controls)
        priority = data.get('priority') or rules.most_urgent(c.priority for c in controls)
        if not priority:
            raise DomainError('Choisissez une priorité (ou liez un constat priorisé).', 'priority_required', status_code=400)
        data['priority'] = priority
        issued_on = data.pop('issued_on', None) or today()
        if not is_manager(actor, ms):
            data.pop('agreed_due', None)
            data.pop('reviewed_on', None)
        action = Action.objects.create(
            mission_site=ms, code=f'ACT-{next_value(f"action:{ms.pk}"):03d}', issued_on=issued_on,
            target_due=rules.target_due(issued_on, target_days_for(ms.mission, priority)), created_by=actor, **data)
        action.controls.set(controls)
        if priority == 'P1':
            _notify_p1(action, actor, request)  # alerte dès la saisie
        return action


class UpdateActionUseCase:
    @transaction.atomic
    def execute(self, action: Action, *, actor, request=None, **data) -> Action:
        ms = action.mission_site
        assert_can_propose(actor, ms)
        if action.status in (ActionStatus.CLOSED_VERIFIED, ActionStatus.CANCELLED):
            raise DomainError('Une action clôturée ou annulée ne peut plus être modifiée.', 'action_closed')
        allowed = MANAGER_FIELDS if is_manager(actor, ms) else ENGINEER_FIELDS
        forbidden = set(data) - allowed
        if forbidden:
            raise DomainError(f"Champ(s) réservé(s) au responsable : {', '.join(sorted(forbidden))}.", 'manager_only_field', status_code=403)
        controls = data.pop('controls', None)
        if controls is not None:
            action.controls.set(_check_controls(ms, controls))
        before_priority = action.priority
        for k, v in data.items():
            setattr(action, k, v)
        if 'priority' in data or 'issued_on' in data:   # le barème de la mission fixe l'échéance cible
            action.target_due = rules.target_due(action.issued_on, target_days_for(ms.mission, action.priority))
        action.save()
        if action.priority == 'P1' and before_priority != 'P1':
            _notify_p1(action, actor, request)
        return action


class TrackActionUseCase:
    """Suivi courant : ouverte ⇄ en cours ⇄ bloquée (la clôture et l'annulation ont leurs propres règles)."""

    def execute(self, action: Action, *, actor, target: str) -> Action:
        assert_can_propose(actor, action.mission_site)
        if not rules.tracking_allowed(action.status, target):
            raise DomainError(f'Passage impossible de « {action.status} » à « {target} ».', 'invalid_transition')
        action.status = target
        action.save(update_fields=['status', 'updated_at'])
        return action


class PostponeActionUseCase:
    @transaction.atomic
    def execute(self, action: Action, *, actor, new_due: date, reason: str, request=None) -> Action:
        assert_manager(actor, action.mission_site)
        if action.status not in rules.ACTIVE:
            raise DomainError('Seule une action active peut être reportée.', 'action_closed')
        if not (reason or '').strip():
            raise DomainError('Le motif du report est obligatoire.', 'reason_required', status_code=400)
        old, _ = rules.effective_due(action.agreed_due, action.target_due)
        ActionPostponement.objects.create(action=action, old_due=old, new_due=new_due, reason=reason.strip(), author=actor)
        action.agreed_due = new_due
        action.save(update_fields=['agreed_due', 'updated_at'])
        audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=action, before={'due': str(old)}, after={'due': str(new_due), 'reason': reason})
        return action


class CloseActionUseCase:
    @transaction.atomic
    def execute(self, action: Action, *, actor, evidence, closed_on: date | None, request=None) -> Action:
        ms = action.mission_site
        assert_manager(actor, ms)
        if action.status not in rules.ACTIVE:
            raise DomainError('Cette action est déjà clôturée ou annulée.', 'action_closed')
        missing = rules.closure_missing(evidence, closed_on, actor)
        if missing:
            raise DomainError('Clôture vérifiée : preuve, date et vérificateur sont obligatoires.', 'closure_incomplete', status_code=400, extra={'missing': missing})
        if evidence.mission_site_id != ms.pk:
            raise DomainError('La preuve de clôture doit appartenir au même dossier.', 'evidence_other_site', status_code=400)
        action.status, action.closure_evidence, action.closed_on, action.verified_by = ActionStatus.CLOSED_VERIFIED, evidence, closed_on, actor
        action.save()
        audit.record(audit.Action.VALIDATE, actor=actor, request=request, obj=action, after={'closed': str(closed_on), 'code': action.code})
        return action


class CancelActionUseCase:
    @transaction.atomic
    def execute(self, action: Action, *, actor, reason: str, request=None) -> Action:
        assert_manager(actor, action.mission_site)
        if action.status not in rules.ACTIVE:
            raise DomainError('Cette action est déjà clôturée ou annulée.', 'action_closed')
        if not (reason or '').strip():
            raise DomainError("Le motif d'annulation est obligatoire.", 'reason_required', status_code=400)
        action.status, action.cancel_reason = ActionStatus.CANCELLED, reason.strip()
        action.save(update_fields=['status', 'cancel_reason', 'updated_at'])
        audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=action, after={'cancelled': reason})
        return action


class DecidePriorityUseCase:
    """Le relecteur tranche quand les priorités des constats liés diffèrent ; la décision est tracée."""

    @transaction.atomic
    def execute(self, action: Action, *, actor, priority: str, reason: str = '', request=None) -> Action:
        assert_manager(actor, action.mission_site)
        proposed = proposed_priority(action) or action.priority
        ActionPriorityDecision.objects.create(action=action, proposed_priority=proposed, retained_priority=priority, reason=reason, decided_by=actor)
        action.priority = priority
        action.target_due = rules.target_due(action.issued_on, target_days_for(action.mission_site.mission, priority))
        action.save(update_fields=['priority', 'target_due', 'updated_at'])
        audit.record(audit.Action.VALUE_EDIT, actor=actor, request=request, obj=action, before={'proposed': proposed}, after={'priority': priority, 'reason': reason})
        if priority == 'P1':
            _notify_p1(action, actor, request)
        return action
