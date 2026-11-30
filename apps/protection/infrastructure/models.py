from django.db import models

from apps.common.infrastructure.base import UUIDModel
from apps.directory.infrastructure.models import Site
from apps.missions.infrastructure.models import MissionSite

D = dict(max_digits=20, decimal_places=4, null=True, blank=True)


class WaterAutonomyCheck(UUIDModel):
    """Relevé d'autonomie en eau d'extinction : le calcul (formule WATER_AUTONOMY) est refait à chaque lecture."""

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='water_checks')
    measure_point = models.CharField(max_length=200)      # point de mesure
    usable_volume_m3 = models.DecimalField(**D)
    flow_m3h = models.DecimalField(**D)
    limits = models.TextField(blank=True)                  # limites de la mesure
    instrument_ref = models.CharField(max_length=120, blank=True)
    measured_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['measure_point']


class ProtectionCheck(UUIDModel):
    """Relevé de protection : valeur exigée vs mesurée. Le résultat est déduit quand les deux valeurs sont chiffrées ; sinon il est saisi."""

    class Kind(models.TextChoices):
        EXTINGUISHERS = 'EXTINGUISHERS', 'Extincteurs'
        SPRINKLERS = 'SPRINKLERS', 'Sprinklers'
        DETECTION = 'DETECTION', 'Détection incendie'
        WATER = 'WATER', "Réseau d'eau incendie"
        ELECTRICAL = 'ELECTRICAL', 'Installations électriques'
        OTHER = 'OTHER', 'Autre'

    class Compare(models.TextChoices):
        GTE = 'GTE', 'Mesuré ≥ exigé'
        LTE = 'LTE', 'Mesuré ≤ exigé'
        EQ = 'EQ', 'Mesuré = exigé'

    class Result(models.TextChoices):
        CONFORM = 'CONFORM', 'Conforme'
        NON_CONFORM = 'NON_CONFORM', 'Non conforme'
        NOT_ASSESSED = 'NOT_ASSESSED', 'À compléter'

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='protection_checks')
    kind = models.CharField(max_length=14, choices=Kind.choices, default=Kind.OTHER)
    criterion = models.CharField(max_length=250)
    compare = models.CharField(max_length=3, choices=Compare.choices, default=Compare.GTE)
    required_value = models.DecimalField(**D)
    measured_value = models.DecimalField(**D)
    unit = models.CharField(max_length=30, blank=True)
    instrument_ref = models.CharField(max_length=120, blank=True)
    measured_on = models.DateField(null=True, blank=True)
    result = models.CharField(max_length=12, choices=Result.choices, default=Result.NOT_ASSESSED)
    comment = models.TextField(blank=True)
    evidence = models.ForeignKey('evidence.Evidence', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['kind', 'criterion']


class ClaimHistory(UUIDModel):
    """Sinistre passé d'un établissement. Reprise d'historique : « à confirmer » tant que l'ingénieur ne l'a pas vérifié."""

    class Source(models.TextChoices):
        DECLARED = 'DECLARED', "Déclaré par l'assuré"
        DOCUMENT = 'DOCUMENT', 'Document'
        PREVIOUS = 'PREVIOUS', 'Mission précédente'

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name='claims')
    recorded_in = models.ForeignKey(MissionSite, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    occurred_on = models.DateField(null=True, blank=True)
    cause = models.CharField(max_length=250)
    amount_fcfa = models.DecimalField(**D)
    consequences = models.TextField(blank=True)
    follow_up = models.TextField(blank=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.DECLARED)
    to_confirm = models.BooleanField(default=True)

    class Meta:
        ordering = ['-occurred_on', '-created_at']


class Interview(UUIDModel):
    """Entretien structuré ; une déclaration non corroborée ne vaut pas constat."""

    class Corroboration(models.TextChoices):
        CORROBORATED = 'CORROBORATED', 'Corroboré'
        UNCORROBORATED = 'UNCORROBORATED', 'Non corroboré'
        CONTRADICTED = 'CONTRADICTED', 'Contredit'

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='interviews')
    interviewee = models.CharField(max_length=150)
    function = models.CharField(max_length=150, blank=True)
    held_on = models.DateField(null=True, blank=True)
    statement = models.TextField()
    corroboration = models.CharField(max_length=14, choices=Corroboration.choices, default=Corroboration.UNCORROBORATED)
    evidence = models.ForeignKey('evidence.Evidence', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['held_on', 'created_at']
