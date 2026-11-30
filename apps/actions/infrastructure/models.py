from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.infrastructure.base import UUIDModel
from apps.evidence.infrastructure.models import Evidence
from apps.inspections.infrastructure.models import Control
from apps.missions.infrastructure.models import MissionSite, Priority


class ActionStatus(models.TextChoices):
    OPEN = 'OPEN', 'Ouverte'
    IN_PROGRESS = 'IN_PROGRESS', 'En cours'
    BLOCKED = 'BLOCKED', 'Bloquée'
    CLOSED_VERIFIED = 'CLOSED_VERIFIED', 'Clôturée (vérifiée)'
    CANCELLED = 'CANCELLED', 'Annulée'


User = settings.AUTH_USER_MODEL


class Action(UUIDModel):
    """Recommandation. Une même intervention peut répondre à plusieurs constats : le budget est porté par l'action (compté une fois)."""

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='actions')
    code = models.CharField(max_length=20)
    expected_result = models.TextField()
    responsible = models.CharField(max_length=200, blank=True)
    priority = models.CharField(max_length=2, choices=Priority.choices)
    issued_on = models.DateField()
    target_due = models.DateField()                              # issued_on + délai du barème de la mission
    agreed_due = models.DateField(null=True, blank=True)         # échéance convenue avec le client
    budget_fcfa = models.DecimalField(max_digits=20, decimal_places=4, null=True, blank=True)  # 0 ≠ non renseigné
    obstacle = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=ActionStatus.choices, default=ActionStatus.OPEN)
    controls = models.ManyToManyField(Control, blank=True, related_name='actions')
    # P1 : mesure conservatoire
    p1_measure = models.TextField(blank=True)
    p1_recipient = models.CharField(max_length=200, blank=True)
    p1_notified_at = models.DateTimeField(null=True, blank=True)
    # clôture vérifiée / annulation
    closure_evidence = models.ForeignKey(Evidence, null=True, blank=True, on_delete=models.SET_NULL, related_name='closes_actions')
    closed_on = models.DateField(null=True, blank=True)
    verified_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    cancel_reason = models.TextField(blank=True)
    reviewed_on = models.DateField(null=True, blank=True)        # revue datée (onglet Actions)
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['mission_site', 'code']
        constraints = [
            models.UniqueConstraint(fields=['mission_site', 'code'], name='uniq_action_code_per_dossier'),
            models.CheckConstraint(condition=Q(budget_fcfa__isnull=True) | Q(budget_fcfa__gte=0), name='action_budget_non_negative'),
            models.CheckConstraint(condition=~Q(status='CANCELLED') | ~Q(cancel_reason=''), name='action_cancel_needs_reason'),
            models.CheckConstraint(condition=~Q(status='CLOSED_VERIFIED') | (Q(closure_evidence__isnull=False) & Q(closed_on__isnull=False) & Q(verified_by__isnull=False)),
                                   name='action_closure_needs_proof_date_verifier'),
        ]
        indexes = [models.Index(fields=['status', 'agreed_due']), models.Index(fields=['mission_site', 'status'])]


class ActionPostponement(UUIDModel):
    """Report d'échéance : conservé avec son auteur et son motif."""

    action = models.ForeignKey(Action, on_delete=models.CASCADE, related_name='postponements')
    old_due = models.DateField()
    new_due = models.DateField()
    reason = models.TextField()
    author = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['created_at']


class ActionPriorityDecision(UUIDModel):
    """Décision du relecteur lorsque les priorités des constats liés diffèrent."""

    action = models.ForeignKey(Action, on_delete=models.CASCADE, related_name='decisions')
    proposed_priority = models.CharField(max_length=2, choices=Priority.choices)
    retained_priority = models.CharField(max_length=2, choices=Priority.choices)
    reason = models.TextField(blank=True)
    decided_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['created_at']
