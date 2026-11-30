from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.infrastructure.base import UUIDModel
from apps.imports.infrastructure.models import private_storage
from apps.missions.infrastructure.models import Mission, MissionSite

User = settings.AUTH_USER_MODEL

DEFAULT_FOOTER = 'RISE’ING Consulting — {reference} — {site} — édition {version} — Page {page}/{pages}'
ALL_SECTIONS = ['summary', 'scope', 'activity', 'exposures', 'prevention', 'claims', 'dependencies', 'capitals', 'scenarios', 'recommendations', 'opinions']


class ReportKind(models.TextChoices):
    SITE = 'SITE', 'Rapport de site'
    GROUP = 'GROUP', 'Synthèse multi-sites'


class ReportStatus(models.TextChoices):
    DRAFT = 'DRAFT', 'Brouillon'
    PUBLISHED = 'PUBLISHED', 'Publié'
    SUPERSEDED = 'SUPERSEDED', 'Remplacé par une édition plus récente'


class ReportTemplate(UUIDModel):
    """Modèle de rapport : sections retenues, pied de page paramétrable, et éventuellement le modèle Word du cabinet (styles, en-tête, logo)."""

    kind = models.CharField(max_length=6, choices=ReportKind.choices)
    name = models.CharField(max_length=150)
    cover_title = models.CharField(max_length=200, blank=True)
    footer_text = models.CharField(max_length=300, default=DEFAULT_FOOTER)   # {reference} {site} {version} {date} {page} {pages}
    sections = models.JSONField(default=list)                                  # clés de ALL_SECTIONS, dans l'ordre d'affichage
    base_docx = models.FileField(upload_to='templates/', storage=private_storage, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ['kind', 'name']


class Report(UUIDModel):
    kind = models.CharField(max_length=6, choices=ReportKind.choices)
    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name='reports')
    mission_site = models.ForeignKey(MissionSite, null=True, blank=True, on_delete=models.CASCADE, related_name='reports')   # rapport de site
    template = models.ForeignKey(ReportTemplate, null=True, blank=True, on_delete=models.SET_NULL, related_name='reports')
    title = models.CharField(max_length=250, blank=True)
    cutoff_date = models.DateField()
    language = models.CharField(max_length=5, default='fr')
    options = models.JSONField(default=dict)         # annexes : photos, controls, actions, charts
    status = models.CharField(max_length=10, choices=ReportStatus.choices, default=ReportStatus.DRAFT)
    version_no = models.PositiveIntegerField(null=True, blank=True)   # numéro d'édition, attribué à la publication
    is_partial = models.BooleanField(default=False)
    snapshot = models.JSONField(default=dict)        # données figées (immuables une fois publié)
    editorial = models.JSONField(default=dict)       # textes de l'ingénieur et du relecteur
    author = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name='+')
    validator = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['mission_site', 'version_no'], condition=Q(version_no__isnull=False, mission_site__isnull=False), name='uniq_site_report_edition'),
            models.UniqueConstraint(fields=['mission', 'kind', 'version_no'], condition=Q(version_no__isnull=False, mission_site__isnull=True), name='uniq_group_report_edition'),
            models.CheckConstraint(condition=Q(kind='SITE', mission_site__isnull=False) | Q(kind='GROUP', mission_site__isnull=True), name='report_scope_matches_kind'),
        ]


class ReportSite(UUIDModel):
    """Périmètre d'un rapport : sites inclus ou en attente, et version du rapport de site retenue."""

    class State(models.TextChoices):
        INCLUDED = 'INCLUDED', 'Inclus'
        PENDING = 'PENDING', 'En attente'

    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name='report_sites')
    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='+')
    state = models.CharField(max_length=8, choices=State.choices)
    retained_report = models.ForeignKey(Report, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    retained_version = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['report', 'mission_site'], name='uniq_report_site')]


def report_file_path(instance, filename):
    return f'reports/{instance.report_id}/{filename}'


class ReportFile(UUIDModel):
    class Format(models.TextChoices):
        DOCX = 'DOCX', 'Word'
        PDF = 'PDF', 'PDF'
        DOCX_RETURNED = 'DOCX_RETURNED', 'Word modifié déposé'

    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name='files')
    format = models.CharField(max_length=14, choices=Format.choices)
    file = models.FileField(upload_to=report_file_path, storage=private_storage, max_length=300)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    author = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name='+')
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ['created_at']


class Stamp(UUIDModel):
    """Cachet du cabinet ou cachet nominatif (inséré seulement si son titulaire publie et a le droit de signer)."""

    class Kind(models.TextChoices):
        FIRM = 'FIRM', 'Cachet du cabinet'
        PERSONAL = 'PERSONAL', 'Cachet nominatif'

    kind = models.CharField(max_length=8, choices=Kind.choices)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name='stamps')
    label = models.CharField(max_length=150)
    image = models.FileField(upload_to='stamps/', storage=private_storage)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['kind', 'label']
        constraints = [models.CheckConstraint(condition=Q(kind='PERSONAL', user__isnull=False) | Q(kind='FIRM'), name='personal_stamp_has_owner')]
