from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.infrastructure.base import UUIDModel
from apps.missions.infrastructure.models import Mission, MissionSite

User = settings.AUTH_USER_MODEL
D = dict(max_digits=24, decimal_places=4, null=True, blank=True)


class InsuranceMargin(UUIDModel):
    mission_site = models.OneToOneField(MissionSite, on_delete=models.CASCADE, related_name='insurance_margin')
    ca_reference = models.DecimalField(**D)
    charges_deductibles = models.DecimalField(**D)
    adjustments = models.DecimalField(**D)
    adjustments_doc = models.TextField(blank=True)               # ajustements documentés
    base_validated = models.BooleanField(default=False)
    indemnity_period_months = models.PositiveIntegerField(null=True, blank=True)
    seasonality = models.TextField(blank=True)
    source = models.CharField(max_length=300, blank=True)
    validated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    validated_at = models.DateTimeField(null=True, blank=True)


class ScenarioKind(models.TextChoices):
    MAIN = 'MAIN', 'Scénario principal'
    ALTERNATIVE = 'ALTERNATIVE', 'Scénario alternatif'
    COMMON = 'COMMON', 'Scénario commun à plusieurs sites'


class Scenario(UUIDModel):
    """Scénario de sinistre. Principal/alternatif : individualisé par site. Commun : événement, périmètre et dépendances documentés."""

    mission_site = models.ForeignKey(MissionSite, null=True, blank=True, on_delete=models.CASCADE, related_name='scenarios')
    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name='scenarios')
    kind = models.CharField(max_length=12, choices=ScenarioKind.choices, default=ScenarioKind.MAIN)
    name = models.CharField(max_length=200)
    event = models.TextField(blank=True)
    hypotheses = models.TextField(blank=True)
    dependency_assumptions = models.TextField(blank=True)
    recovery_horizon_months = models.PositiveIntegerField(null=True, blank=True)
    damage_buildings = models.DecimalField(**D)
    damage_equipment = models.DecimalField(**D)
    damage_stock_own = models.DecimalField(**D)
    third_party_goods = models.DecimalField(**D)
    extra_costs = models.DecimalField(**D)
    salvage = models.DecimalField(**D)
    is_validated = models.BooleanField(default=False)
    validated_total = models.DecimalField(**D)
    validated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    validated_at = models.DateTimeField(null=True, blank=True)
    validated_formulas = models.JSONField(default=dict, blank=True)
    sites = models.ManyToManyField(MissionSite, blank=True, related_name='common_scenarios')   # périmètre d'un scénario commun

    class Meta:
        ordering = ['kind', 'name']
        constraints = [models.CheckConstraint(condition=Q(kind='COMMON', mission_site__isnull=True) | ~Q(kind='COMMON') & Q(mission_site__isnull=False),
                                              name='scenario_site_xor_common')]


class ScenarioPeriod(UUIDModel):
    scenario = models.ForeignKey(Scenario, on_delete=models.CASCADE, related_name='periods')
    label = models.CharField(max_length=120)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    expected_revenue = models.DecimalField(**D)
    residual_revenue = models.DecimalField(**D)
    margin_rate = models.DecimalField(max_digits=9, decimal_places=4, null=True, blank=True)   # en %
    fixed_charge_savings = models.DecimalField(**D)
    extra_costs = models.DecimalField(**D)
    source = models.CharField(max_length=300, blank=True)
    rate_validated = models.BooleanField(default=False)

    class Meta:
        ordering = ['start_date', 'created_at']
