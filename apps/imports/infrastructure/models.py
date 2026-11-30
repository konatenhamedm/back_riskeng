from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models

from apps.common.infrastructure.base import UUIDModel


def private_storage():
    return FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT)


class JobKind(models.TextChoices):
    CATALOGUE = 'CATALOGUE', 'Catalogue de contrôles (Checklist)'
    SITES = 'SITES', 'Établissements (Sites)'


class JobStatus(models.TextChoices):
    PREVIEW = 'PREVIEW', 'Aperçu'
    APPLIED = 'APPLIED', 'Appliqué'
    FAILED = 'FAILED', 'Échec'


class ImportJob(UUIDModel):
    kind = models.CharField(max_length=12, choices=JobKind.choices)
    file = models.FileField(upload_to='imports/', storage=private_storage)
    filename = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=JobStatus.choices, default=JobStatus.PREVIEW)
    stats = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


class ImportRowError(models.Model):
    job = models.ForeignKey(ImportJob, on_delete=models.CASCADE, related_name='errors')
    level = models.CharField(max_length=8, default='error')  # error (bloquant) | warning
    sheet = models.CharField(max_length=80)
    row = models.PositiveIntegerField(null=True, blank=True)
    field = models.CharField(max_length=60, blank=True)
    message = models.CharField(max_length=300)

    class Meta:
        ordering = ['id']


class LegacyIdMap(models.Model):
    """Correspondance clé du classeur → objet créé : garantit qu'une relance ne crée aucun doublon."""

    sheet = models.CharField(max_length=80)
    legacy_key = models.CharField(max_length=200)
    object_type = models.CharField(max_length=60)
    object_id = models.UUIDField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['sheet', 'legacy_key'], name='uniq_legacy_key')]
