from rest_framework import serializers

from apps.inspections.application.use_cases import evaluate_control
from apps.inspections.infrastructure.models import Control, Measurement, Zone
from apps.missions.infrastructure.models import Priority, Visit
from apps.questionnaires.infrastructure.models import VerificationMode


class ZoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = Zone
        fields = ['id', 'mission_site', 'name', 'kind']
        read_only_fields = ['id']


class MeasurementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Measurement
        fields = ['id', 'control', 'label', 'required_value', 'measured_value', 'unit', 'instrument_ref']
        read_only_fields = ['id', 'control']


class ControlSerializer(serializers.ModelSerializer):
    code = serializers.CharField(source='question.code', read_only=True)
    question_label = serializers.CharField(source='question.label', read_only=True)
    guidance = serializers.CharField(source='question.guidance', read_only=True)
    expected_checks = serializers.CharField(source='question.expected_checks', read_only=True)
    allowed_modes = serializers.JSONField(source='question.allowed_modes', read_only=True)
    theme = serializers.UUIDField(source='question.theme_id', read_only=True)
    theme_label = serializers.CharField(source='question.theme.label', read_only=True)
    module_label = serializers.CharField(source='question.module.label', read_only=True, default=None)
    zone_name = serializers.CharField(source='zone.name', read_only=True, default=None)
    engineer_name = serializers.CharField(source='engineer.full_name', read_only=True, default=None)
    measurements = MeasurementSerializer(many=True, read_only=True)
    evidence_ids = serializers.SerializerMethodField()
    actions = serializers.SerializerMethodField()
    completeness = serializers.SerializerMethodField()

    class Meta:
        model = Control
        fields = ['id', 'mission_site', 'question', 'code', 'question_label', 'guidance', 'expected_checks', 'allowed_modes', 'theme', 'theme_label',
                  'module_label', 'visit', 'zone', 'zone_name', 'asset_ref', 'verification_mode', 'rating', 'na_reason', 'finding', 'priority',
                  'assessed_on', 'engineer', 'engineer_name', 'version', 'measurements', 'evidence_ids', 'actions', 'completeness']
        read_only_fields = ['id', 'mission_site', 'question', 'engineer', 'version']

    def get_evidence_ids(self, obj) -> list[str]:
        return [str(e.pk) for e in obj.evidences.all()]

    def get_actions(self, obj) -> list[dict]:
        return [{'id': str(a.pk), 'code': a.code, 'priority': a.priority, 'status': a.status} for a in obj.actions.all()]

    def get_completeness(self, obj) -> dict:
        return evaluate_control(obj).as_dict()


class ControlUpdateSerializer(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)
    zone = serializers.PrimaryKeyRelatedField(queryset=Zone.objects.all(), required=False, allow_null=True)
    visit = serializers.PrimaryKeyRelatedField(queryset=Visit.objects.all(), required=False, allow_null=True)
    asset_ref = serializers.CharField(required=False, allow_blank=True, max_length=150)
    verification_mode = serializers.ChoiceField(choices=VerificationMode.choices, required=False, allow_blank=True)
    rating = serializers.ChoiceField(choices=[('NOT_VERIFIED', ''), ('SATISFACTORY', ''), ('TO_IMPROVE', ''), ('INSUFFICIENT', ''), ('NOT_APPLICABLE', '')], required=False)
    na_reason = serializers.CharField(required=False, allow_blank=True)
    finding = serializers.CharField(required=False, allow_blank=True)
    priority = serializers.ChoiceField(choices=Priority.choices, required=False, allow_blank=True)
    assessed_on = serializers.DateField(required=False, allow_null=True)


class AcceptedLimitSerializer(serializers.ModelSerializer):
    accepted_by_name = serializers.CharField(source='accepted_by.full_name', read_only=True, default=None)

    class Meta:
        from apps.inspections.infrastructure.models import AcceptedLimit as _M
        model = _M
        fields = ['id', 'mission_site', 'scope', 'reference', 'description', 'reason', 'accepted_by_name', 'created_at']
        read_only_fields = ['id', 'mission_site', 'accepted_by_name', 'created_at']
