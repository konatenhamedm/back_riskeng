from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.infrastructure.base import UUIDModel
from apps.missions.infrastructure.models import MissionSite, Priority, Visit
from apps.questionnaires.infrastructure.models import Question, VerificationMode


class Rating(models.TextChoices):
    NOT_VERIFIED = 'NOT_VERIFIED', 'Non vérifié'
    SATISFACTORY = 'SATISFACTORY', 'Satisfaisant'
    TO_IMPROVE = 'TO_IMPROVE', 'À améliorer'
    INSUFFICIENT = 'INSUFFICIENT', 'Insuffisant'
    NOT_APPLICABLE = 'NOT_APPLICABLE', 'Non applicable'


class Zone(UUIDModel):
    """Zone ou actif d'un site (bâtiment, atelier, chaudière…)."""

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='zones')
    name = models.CharField(max_length=150)
    kind = models.CharField(max_length=10, choices=[('ZONE', 'Zone'), ('ASSET', 'Actif')], default='ZONE')

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['mission_site', 'name'], name='uniq_zone_name_per_dossier')]


class Control(UUIDModel):
    """Contrôle renseigné : une question appliquée à un dossier (et éventuellement à une zone)."""

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='controls')
    question = models.ForeignKey(Question, on_delete=models.PROTECT, related_name='controls')
    visit = models.ForeignKey(Visit, null=True, blank=True, on_delete=models.SET_NULL, related_name='controls')
    zone = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.PROTECT, related_name='controls')
    asset_ref = models.CharField(max_length=150, blank=True)
    verification_mode = models.CharField(max_length=30, choices=VerificationMode.choices, blank=True)
    rating = models.CharField(max_length=15, choices=Rating.choices, default=Rating.NOT_VERIFIED)
    na_reason = models.TextField(blank=True)
    finding = models.TextField(blank=True)
    priority = models.CharField(max_length=2, choices=Priority.choices, blank=True)
    assessed_on = models.DateField(null=True, blank=True)
    engineer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    version = models.PositiveIntegerField(default=1)  # concurrence optimiste

    class Meta:
        ordering = ['question__theme__order', 'question__order', 'question__code']
        constraints = [
            models.UniqueConstraint(fields=['mission_site', 'question'], condition=Q(zone__isnull=True), name='uniq_control_no_zone'),
            models.UniqueConstraint(fields=['mission_site', 'question', 'zone'], condition=Q(zone__isnull=False), name='uniq_control_zone'),
        ]
        indexes = [models.Index(fields=['mission_site', 'rating'])]


class Measurement(UUIDModel):
    """Valeur requise / mesurée d'un essai, avec unité et référence de l'instrument."""

    control = models.ForeignKey(Control, on_delete=models.CASCADE, related_name='measurements')
    label = models.CharField(max_length=150)
    required_value = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    measured_value = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)  # 0 saisi ≠ vide
    unit = models.CharField(max_length=30, blank=True)
    instrument_ref = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ['created_at']


class AcceptedLimit(UUIDModel):
    """Limite acceptée par le relecteur (CdC §5) : un point resté incomplet ou une restriction de visite, reconnu et motivé.
    Elle figure dans « périmètre et limites de visite » du rapport ; elle ne transforme jamais un poste incomplet en capital validé."""

    class Scope(models.TextChoices):
        GENERAL = 'GENERAL', 'Général'
        CONTROL = 'CONTROL', 'Contrôle'
        CAPITAL = 'CAPITAL', 'Capitaux'
        SCENARIO = 'SCENARIO', 'Scénario'
        ACTION = 'ACTION', 'Action'

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='accepted_limits')
    scope = models.CharField(max_length=10, choices=Scope.choices, default=Scope.GENERAL)
    reference = models.CharField(max_length=80, blank=True)       # code du contrôle, catégorie, nom du scénario…
    description = models.TextField()
    reason = models.TextField()
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['created_at']
