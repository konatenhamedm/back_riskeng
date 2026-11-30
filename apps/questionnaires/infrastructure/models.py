from django.db import models

from apps.common.infrastructure.base import UUIDModel


class Theme(UUIDModel):
    code = models.CharField(max_length=40, unique=True)
    label = models.CharField(max_length=150)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order', 'code']

    def __str__(self):
        return self.label


class ActivityModule(UUIDModel):
    """Module de questions propre à une activité (ex. agro-industrie, chaîne du froid)."""

    code = models.CharField(max_length=40, unique=True)
    label = models.CharField(max_length=150)

    class Meta:
        ordering = ['label']

    def __str__(self):
        return self.label


class VersionStatus(models.TextChoices):
    DRAFT = 'DRAFT', 'Brouillon'
    PUBLISHED = 'PUBLISHED', 'Publiée'
    ARCHIVED = 'ARCHIVED', 'Archivée'


class QuestionnaireVersion(UUIDModel):
    """Version du catalogue. Immuable une fois publiée : les dossiers gardent la version figée à leur création."""

    name = models.CharField(max_length=150)
    version_no = models.PositiveIntegerField(unique=True)
    status = models.CharField(max_length=10, choices=VersionStatus.choices, default=VersionStatus.DRAFT)
    published_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-version_no']

    def __str__(self):
        return f'{self.name} v{self.version_no}'


class VerificationMode(models.TextChoices):
    MAINTENANCE_DECLARATION = 'MAINTENANCE_DECLARATION', "Déclaration d'entretien"
    DIRECT_OBSERVATION = 'DIRECT_OBSERVATION', 'Observation directe'
    DOCUMENTED_TEST = 'DOCUMENTED_TEST', 'Essai documenté'


class Question(UUIDModel):
    version = models.ForeignKey(QuestionnaireVersion, on_delete=models.CASCADE, related_name='questions')
    code = models.CharField(max_length=40)
    theme = models.ForeignKey(Theme, on_delete=models.PROTECT, related_name='questions')
    module = models.ForeignKey(ActivityModule, null=True, blank=True, on_delete=models.PROTECT, related_name='questions')  # NULL = question commune
    label = models.TextField()
    guidance = models.TextField(blank=True)
    expected_checks = models.TextField(blank=True)
    allowed_modes = models.JSONField(default=list, blank=True)
    order = models.PositiveIntegerField(default=0)
    is_required = models.BooleanField(default=True)

    class Meta:
        ordering = ['theme__order', 'order', 'code']
        constraints = [models.UniqueConstraint(fields=['version', 'code'], name='uniq_question_code_per_version')]

    def __str__(self):
        return f'{self.code} — {self.label[:60]}'
