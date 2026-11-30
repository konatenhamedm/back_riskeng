import uuid

from django.db import models


class UUIDModel(models.Model):
    """Identifiant stable (UUID) + horodatage : base de toutes les entités métier."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
