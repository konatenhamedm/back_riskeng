from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.common.infrastructure.base import UUIDModel
from apps.directory.infrastructure.models import Organization, Site
from apps.questionnaires.infrastructure.models import ActivityModule, QuestionnaireVersion

User = settings.AUTH_USER_MODEL


class Priority(models.TextChoices):
    P1 = 'P1', 'P1 · rouge'
    P2 = 'P2', 'P2 · orange'
    P3 = 'P3', 'P3 · jaune'
    P4 = 'P4', 'P4 · bleu'


class PriorityScale(UUIDModel):
    """Barème de priorités configurable par mission (délais cibles en jours)."""

    name = models.CharField(max_length=120, unique=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class PriorityScaleLevel(models.Model):
    scale = models.ForeignKey(PriorityScale, on_delete=models.CASCADE, related_name='levels')
    priority = models.CharField(max_length=2, choices=Priority.choices)
    label = models.CharField(max_length=80)
    color = models.CharField(max_length=20)
    target_days = models.PositiveIntegerField()
    requires_same_day_alert = models.BooleanField(default=False)

    class Meta:
        ordering = ['priority']
        constraints = [models.UniqueConstraint(fields=['scale', 'priority'], name='uniq_scale_priority')]


class MissionStatus(models.TextChoices):
    DRAFT = 'DRAFT', 'Brouillon'
    ACTIVE = 'ACTIVE', 'En cours'
    CLOSED = 'CLOSED', 'Clôturée'


class Mission(UUIDModel):
    reference = models.CharField(max_length=40, unique=True)
    object = models.CharField('Objet', max_length=300)
    mandant = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name='missions_as_mandant')
    insured = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name='missions_as_insured')
    start_date = models.DateField()
    end_date = models.DateField()
    manager = models.ForeignKey(User, on_delete=models.PROTECT, related_name='managed_missions')
    status = models.CharField(max_length=10, choices=MissionStatus.choices, default=MissionStatus.DRAFT)
    priority_scale = models.ForeignKey(PriorityScale, on_delete=models.PROTECT, related_name='missions')
    parent_mission = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='campaigns')
    cutoff_date = models.DateField('Date d’arrêté', null=True, blank=True)

    class Meta:
        ordering = ['-start_date', 'reference']
        constraints = [models.CheckConstraint(condition=Q(end_date__gte=F('start_date')), name='mission_dates_ordered')]

    def __str__(self):
        return self.reference


class OrgRole(models.TextChoices):
    MANDANT = 'MANDANT', 'Mandant'
    INSURER = 'INSURER', 'Assureur'
    BROKER = 'BROKER', 'Courtier'
    INSURED_GROUP = 'INSURED_GROUP', 'Groupe assuré'
    OPERATING_COMPANY = 'OPERATING_COMPANY', 'Société exploitante'


class MissionOrganization(UUIDModel):
    """Rôle d'une organisation dans une mission (les rôles ne sont jamais portés par l'organisation)."""

    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name='organizations')
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name='mission_roles')
    role = models.CharField(max_length=20, choices=OrgRole.choices)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['mission', 'organization', 'role'], name='uniq_mission_org_role')]


class SiteStatus(models.TextChoices):
    PREPARATION = 'PREPARATION', 'Préparation'
    IN_PROGRESS = 'IN_PROGRESS', 'Visite en cours'
    SUBMITTED = 'SUBMITTED', 'Soumis'
    TO_COMPLETE = 'TO_COMPLETE', 'À compléter'
    VALIDATED = 'VALIDATED', 'Validé'
    PUBLISHED = 'PUBLISHED', 'Publié'


class MissionSite(UUIDModel):
    """Dossier de site : rattache un établissement à une mission (un même site peut revenir dans une mission ultérieure)."""

    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name='mission_sites')
    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name='mission_sites')
    engineer = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name='assigned_sites')
    status = models.CharField(max_length=12, choices=SiteStatus.choices, default=SiteStatus.PREPARATION)
    questionnaire_version = models.ForeignKey(QuestionnaireVersion, null=True, blank=True, on_delete=models.PROTECT, related_name='mission_sites')
    activity_modules = models.ManyToManyField(ActivityModule, blank=True, related_name='mission_sites')
    selected_in_scope = models.BooleanField(default=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    validated_at = models.DateTimeField(null=True, blank=True)
    validated_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    retained_report_version = models.PositiveIntegerField(null=True, blank=True)
    carried_over_from = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['site__name']
        constraints = [models.UniqueConstraint(fields=['mission', 'site'], name='uniq_mission_site')]


class Visit(UUIDModel):
    mission_site = models.ForeignKey(MissionSite, on_delete=models.CASCADE, related_name='visits')
    visited_on = models.DateField()
    restrictions = models.TextField(blank=True)
    is_follow_up = models.BooleanField(default=False)

    class Meta:
        ordering = ['visited_on']


class VisitParticipant(UUIDModel):
    visit = models.ForeignKey(Visit, on_delete=models.CASCADE, related_name='participants')
    name = models.CharField(max_length=150)
    function = models.CharField(max_length=150, blank=True)
    organization = models.CharField(max_length=200, blank=True)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')


class SiteDependency(UUIDModel):
    """Dépendance entre deux sites d'une mission, déclarée explicitement."""

    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name='dependencies')
    from_site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name='dependencies_out')
    to_site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name='dependencies_in')
    kind = models.CharField(max_length=80, blank=True)
    description = models.TextField(blank=True)
    assumptions = models.TextField(blank=True)
    delay_days = models.PositiveIntegerField(null=True, blank=True)
    fallback_capacity = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=~Q(from_site=F('to_site')), name='dependency_distinct_sites')]
