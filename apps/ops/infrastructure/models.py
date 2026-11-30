from django.conf import settings
from django.db import models

from apps.common.infrastructure.base import UUIDModel
from apps.imports.infrastructure.models import private_storage


def export_path(instance, filename):
    return f'exports/{filename}'


class OpsExport(UUIDModel):
    """Export de réversibilité généré par un administrateur : archive téléchargeable, avec son empreinte."""

    file = models.FileField(upload_to=export_path, storage=private_storage, max_length=300)
    filename = models.CharField(max_length=200)
    size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    counts = models.JSONField(default=dict)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['-created_at']
