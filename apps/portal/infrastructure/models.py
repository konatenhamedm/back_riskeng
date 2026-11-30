from django.conf import settings
from django.db import models

from apps.common.infrastructure.base import UUIDModel


class ShareLink(UUIDModel):
    """Partage d'un rapport PUBLIÉ avec un destinataire externe : lien + code d'accès transmis séparément."""

    report = models.ForeignKey('reporting.Report', on_delete=models.CASCADE, related_name='shares')
    recipient_email = models.EmailField()
    recipient_name = models.CharField(max_length=150, blank=True)
    token_hash = models.CharField(max_length=64, unique=True)       # SHA-256 du jeton du lien (le jeton n'est jamais stocké)
    code_hash = models.CharField(max_length=200)                    # code d'accès haché (PBKDF2)
    formats = models.JSONField(default=list)                        # ['PDF'] et/ou ['DOCX']
    encrypt_pdf = models.BooleanField(default=True)                 # PDF livré chiffré (AES-256) avec le code d'accès
    expires_at = models.DateTimeField()
    max_downloads = models.PositiveSmallIntegerField(default=10)
    downloads = models.PositiveSmallIntegerField(default=0)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    locked_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_access_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['-created_at']
