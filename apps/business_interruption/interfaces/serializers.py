from rest_framework import serializers

from apps.business_interruption.application import calc as bcalc
from apps.business_interruption.infrastructure.models import InsuranceMargin, Scenario, ScenarioPeriod
from apps.missions.infrastructure.models import MissionSite


class MarginSerializer(serializers.ModelSerializer):
    report = serializers.SerializerMethodField()
    validated_by_name = serializers.CharField(source='validated_by.full_name', read_only=True, default=None)

    class Meta:
        model = InsuranceMargin
        fields = ['id', 'mission_site', 'ca_reference', 'charges_deductibles', 'adjustments', 'adjustments_doc', 'base_validated', 'indemnity_period_months',
                  'seasonality', 'source', 'validated_by_name', 'validated_at', 'report']
        read_only_fields = ['id', 'mission_site']

    def get_report(self, o):
        return bcalc.margin_report(self.context['registry'], o)


class PeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScenarioPeriod
        fields = ['id', 'scenario', 'label', 'start_date', 'end_date', 'expected_revenue', 'residual_revenue', 'margin_rate', 'fixed_charge_savings', 'extra_costs',
                  'source', 'rate_validated']
        read_only_fields = ['id', 'scenario']


class ScenarioSerializer(serializers.ModelSerializer):
    periods = PeriodSerializer(many=True, read_only=True)
    report = serializers.SerializerMethodField()
    sites = serializers.PrimaryKeyRelatedField(queryset=MissionSite.objects.all(), many=True, required=False)
    mission_site = serializers.PrimaryKeyRelatedField(queryset=MissionSite.objects.all(), required=False, allow_null=True)
    validated_by_name = serializers.CharField(source='validated_by.full_name', read_only=True, default=None)

    class Meta:
        model = Scenario
        fields = ['id', 'mission', 'mission_site', 'kind', 'name', 'event', 'hypotheses', 'dependency_assumptions', 'recovery_horizon_months', 'damage_buildings',
                  'damage_equipment', 'damage_stock_own', 'third_party_goods', 'extra_costs', 'salvage', 'is_validated', 'validated_total', 'validated_by_name',
                  'validated_at', 'validated_formulas', 'sites', 'periods', 'report']
        read_only_fields = ['id', 'mission', 'is_validated', 'validated_total', 'validated_at', 'validated_formulas']

    def get_report(self, o):
        return bcalc.scenario_report(self.context['registry'], o)
