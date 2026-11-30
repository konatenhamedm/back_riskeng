from django.conf import settings
from django.db import models

from apps.common.infrastructure.base import UUIDModel
from apps.inspections.infrastructure.models import Zone
from apps.missions.infrastructure.models import MissionSite

User = settings.AUTH_USER_MODEL
D = dict(max_digits=24, decimal_places=4, null=True, blank=True)   # NULL = non renseigné ; 0 = valeur saisie


class Ownership(models.TextChoices):
    OWN = 'OWN', 'Propre'
    THIRD_PARTY = 'THIRD_PARTY', 'Bien de tiers'


class Category(models.TextChoices):
    BUILDING = 'BUILDING', 'Bâtiments'
    EQUIPMENT = 'EQUIPMENT', 'Équipements'
    STOCK_OWN = 'STOCK_OWN', 'Stocks propres'
    STOCK_THIRD = 'STOCK_THIRD', 'Biens de tiers (stocks)'


class InventoryLine(UUIDModel):
    """Socle commun : rattachement à la zone, propriété, inclusion au capital, source et date, validation."""

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='%(class)s_lines')
    zone = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    name = models.CharField(max_length=200)
    ownership = models.CharField(max_length=12, choices=Ownership.choices, default=Ownership.OWN)
    included_in_capital = models.BooleanField(default=True)
    source = models.CharField(max_length=300, blank=True)
    price_date = models.DateField(null=True, blank=True)
    assumptions = models.TextField(blank=True)
    validated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    validated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True
        ordering = ['name']


class Building(InventoryLine):
    retained_surface_m2 = models.DecimalField(**D)
    unit_rebuild_cost = models.DecimalField(**D)
    ancillary_costs = models.DecimalField(**D)
    basis = models.CharField(max_length=120, blank=True)            # ex. reconstruction à neuf
    vat_included = models.BooleanField(null=True, blank=True)
    exclusions = models.TextField(blank=True)


class Equipment(InventoryLine):
    quantity = models.DecimalField(**D)
    unit_price_fx = models.DecimalField(**D)
    currency = models.CharField(max_length=3, default='XOF')
    fx_rate = models.DecimalField(max_digits=20, decimal_places=6, null=True, blank=True)   # FCFA pour 1 unité de devise
    fx_source = models.CharField(max_length=200, blank=True)
    fx_date = models.DateField(null=True, blank=True)
    ancillary_fcfa = models.DecimalField(**D)


class StockBasis(models.TextChoices):
    VISIT_DAY = 'VISIT_DAY', 'Jour de visite'
    PEAK = 'PEAK', 'Pointe'


class StockItem(InventoryLine):
    quantity = models.DecimalField(**D)
    unit_cost_visit = models.DecimalField(**D)
    unit_cost_peak = models.DecimalField(**D)
    retained_basis = models.CharField(max_length=10, choices=StockBasis.choices, default=StockBasis.VISIT_DAY)  # une seule base retenue


class CapitalReconciliation(UUIDModel):
    """Rapprochement déclaré / évalué par catégorie et valeur validée (instantané figé avec les versions de formules utilisées)."""

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='reconciliations')
    category = models.CharField(max_length=12, choices=Category.choices)
    declared = models.DecimalField(**D)
    is_reviewed = models.BooleanField(default=False)
    bases_comparable = models.BooleanField(null=True, blank=True)
    comparability_note = models.TextField(blank=True)
    validated_value = models.DecimalField(**D)
    validated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    validated_at = models.DateTimeField(null=True, blank=True)
    validated_formulas = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['mission_site', 'category'], name='uniq_reconciliation_category')]
