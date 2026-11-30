from django.conf import settings
from django.db import models

from apps.common.infrastructure.base import UUIDModel
from apps.imports.infrastructure.models import private_storage
from apps.inspections.infrastructure.models import Control, Zone
from apps.missions.infrastructure.models import MissionSite
from apps.questionnaires.infrastructure.models import VerificationMode


class ScanStatus(models.TextChoices):
    PENDING = 'PENDING', 'En attente'
    CLEAN = 'CLEAN', 'Sain'
    INFECTED = 'INFECTED', 'Infecté'


def evidence_path(instance, filename):
    return f'evidence/{instance.mission_site_id}/{filename}'


class Evidence(UUIDModel):
    """Preuve (photo, document). Une preuve peut concerner plusieurs contrôles du MÊME dossier."""

    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='evidences')
    file = models.FileField(upload_to=evidence_path, storage=private_storage, max_length=300)
    original_name = models.CharField(max_length=255, blank=True)
    mime = models.CharField(max_length=60)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    kind = models.CharField(max_length=30, choices=VerificationMode.choices, default=VerificationMode.DIRECT_OBSERVATION)
    caption = models.CharField(max_length=300, blank=True)
    zone = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.SET_NULL, related_name='evidences')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    taken_at = models.DateTimeField(null=True, blank=True)
    is_restricted = models.BooleanField(default=False)  # exclue des exports externes
    scan_status = models.CharField(max_length=10, choices=ScanStatus.choices, default=ScanStatus.CLEAN)
    client_uuid = models.UUIDField(null=True, blank=True, unique=True)  # idempotence des envois (R03)
    controls = models.ManyToManyField(Control, blank=True, related_name='evidences')

    class Meta:
        ordering = ['created_at']
