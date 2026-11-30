from rest_framework import serializers

from apps.actions.application.use_cases import is_manager, proposed_priority, today
from apps.actions.domain import rules
from apps.actions.infrastructure.models import Action, ActionPostponement, ActionPriorityDecision, ActionStatus
from apps.evidence.infrastructure.models import Evidence
from apps.inspections.infrastructure.models import Control
from apps.missions.infrastructure.models import Priority


class PostponementSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source='author.full_name', read_only=True, default=None)

    class Meta:
        model = ActionPostponement
        fields = ['id', 'old_due', 'new_due', 'reason', 'author_name', 'created_at']


class DecisionSerializer(serializers.ModelSerializer):
    decided_by_name = serializers.CharField(source='decided_by.full_name', read_only=True, default=None)

    class Meta:
        model = ActionPriorityDecision
        fields = ['id', 'proposed_priority', 'retained_priority', 'reason', 'decided_by_name', 'created_at']


class ActionSerializer(serializers.ModelSerializer):
    """Lecture : l'échéance et le retard sont calculés à la date de suivi (`as_of`, par défaut aujourd'hui)."""

    site_name = serializers.CharField(source='mission_site.site.name', read_only=True)
    mission = serializers.UUIDField(source='mission_site.mission_id', read_only=True)
    mission_reference = serializers.CharField(source='mission_site.mission.reference', read_only=True)
    controls = serializers.SerializerMethodField()
    due_date = serializers.SerializerMethodField()
    due_basis = serializers.SerializerMethodField()
    is_overdue = serializers.SerializerMethodField()
    days_late = serializers.SerializerMethodField()
    p1_alert = serializers.SerializerMethodField()
    p1_missing = serializers.SerializerMethodField()
    proposed_priority = serializers.SerializerMethodField()
    priority_conflict = serializers.SerializerMethodField()
    verified_by_name = serializers.CharField(source='verified_by.full_name', read_only=True, default=None)
    closed_after_visit = serializers.SerializerMethodField()
    postponements = PostponementSerializer(many=True, read_only=True)
    decisions = DecisionSerializer(many=True, read_only=True)
    can_manage = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()

    class Meta:
        model = Action
        fields = ['id', 'code', 'mission_site', 'site_name', 'mission', 'mission_reference', 'expected_result', 'responsible', 'priority', 'issued_on',
                  'target_due', 'agreed_due', 'due_date', 'due_basis', 'is_overdue', 'days_late', 'budget_fcfa', 'obstacle', 'status', 'controls',
                  'p1_alert', 'p1_missing', 'p1_measure', 'p1_recipient', 'p1_notified_at', 'proposed_priority', 'priority_conflict',
                  'closure_evidence', 'closed_on', 'verified_by_name', 'closed_after_visit', 'cancel_reason', 'reviewed_on', 'postponements',
                  'decisions', 'can_manage', 'can_edit', 'created_at']

    def _as_of(self):
        return self.context.get('as_of') or today()

    def _od(self, o):
        return rules.overdue(o.status, o.agreed_due, o.target_due, self._as_of())

    def get_controls(self, o) -> list[dict]:
        return [{'id': str(c.pk), 'code': c.question.code, 'priority': c.priority, 'rating': c.rating} for c in o.controls.all()]

    def get_due_date(self, o):
        return rules.effective_due(o.agreed_due, o.target_due)[0]

    def get_due_basis(self, o) -> str:
        return rules.effective_due(o.agreed_due, o.target_due)[1]

    def get_is_overdue(self, o) -> bool:
        return self._od(o)[0]

    def get_days_late(self, o) -> int:
        return self._od(o)[1]

    def get_p1_alert(self, o) -> bool:
        return o.priority == 'P1' and o.status in rules.ACTIVE

    def get_p1_missing(self, o) -> list[str]:
        return rules.p1_missing(o.priority, o.p1_measure, o.p1_recipient, o.p1_notified_at) if o.status in rules.ACTIVE else []

    def get_proposed_priority(self, o):
        return proposed_priority(o)

    def get_priority_conflict(self, o) -> bool:
        """Les priorités diffèrent (entre constats liés, ou avec celle de l'action) : la plus urgente est proposée,
        et le relecteur doit trancher. Résolu dès qu'une décision est tracée."""
        prios = {c.priority for c in o.controls.all() if c.priority} | {o.priority}
        return len(prios) > 1 and not o.decisions.exists()

    def get_can_manage(self, o) -> bool:
        return o.status in rules.ACTIVE and is_manager(self.context['request'].user, o.mission_site)

    def get_can_edit(self, o) -> bool:
        u = self.context['request'].user
        ms = o.mission_site
        return o.status in rules.ACTIVE and (is_manager(u, ms) or (ms.engineer_id == u.id and ms.status in ('IN_PROGRESS', 'TO_COMPLETE')))

    def get_closed_after_visit(self, o) -> bool:
        """Distingue les constats faits à la visite des clôtures enregistrées après celle-ci."""
        if not o.closed_on:
            return False
        last = max((v.visited_on for v in o.mission_site.visits.all()), default=None)
        return last is not None and o.closed_on > last


class ActionWriteSerializer(serializers.Serializer):
    expected_result = serializers.CharField()
    responsible = serializers.CharField(required=False, allow_blank=True, max_length=200)
    priority = serializers.ChoiceField(choices=Priority.choices, required=False)
    issued_on = serializers.DateField(required=False)
    agreed_due = serializers.DateField(required=False, allow_null=True)
    reviewed_on = serializers.DateField(required=False, allow_null=True)
    budget_fcfa = serializers.DecimalField(max_digits=20, decimal_places=4, required=False, allow_null=True, min_value=0)
    obstacle = serializers.CharField(required=False, allow_blank=True)
    controls = serializers.PrimaryKeyRelatedField(queryset=Control.objects.all(), many=True, required=False)
    p1_measure = serializers.CharField(required=False, allow_blank=True)
    p1_recipient = serializers.CharField(required=False, allow_blank=True, max_length=200)
    p1_notified_at = serializers.DateTimeField(required=False, allow_null=True)


class ActionCreateSerializer(ActionWriteSerializer):
    mission_site = serializers.UUIDField()
    id = serializers.UUIDField(required=False)       # fourni par le client pour une création hors connexion (rejouable)


class PostponeSerializer(serializers.Serializer):
    new_due = serializers.DateField()
    reason = serializers.CharField()


class CloseSerializer(serializers.Serializer):
    evidence = serializers.PrimaryKeyRelatedField(queryset=Evidence.objects.all(), required=False, allow_null=True)
    closed_on = serializers.DateField(required=False, allow_null=True)


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField()


class DecideSerializer(serializers.Serializer):
    priority = serializers.ChoiceField(choices=Priority.choices)
    reason = serializers.CharField(required=False, allow_blank=True)


class TrackSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[ActionStatus.OPEN, ActionStatus.IN_PROGRESS, ActionStatus.BLOCKED])
