"""Vues en lecture seule pour le RH : ce que l'entreprise assurée peut consulter de son propre périmètre.

Périmètre = établissements dont `operating_company` est une entreprise du RH. Tout est filtré côté serveur ;
volontairement exclus : budgets, obstacles, mesures conservatoires, brouillons, données de visite, autres entreprises."""
from datetime import timedelta

from django.db.models import Count, Q
from django.http import FileResponse
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.accounts.application import audit
from apps.actions.infrastructure.models import Action, ActionStatus
from apps.common.exceptions import DomainError
from apps.common.permissions import RoleBasedPermission
from apps.common.roles import HR_ROLES
from apps.directory.infrastructure.models import Site
from apps.hr.application import scope
from apps.hr.infrastructure.models import Employee
from apps.reporting.infrastructure.models import Report, ReportKind, ReportStatus

OPEN_STATES = (ActionStatus.OPEN, ActionStatus.IN_PROGRESS, ActionStatus.BLOCKED)
ORG_PARAM = OpenApiParameter('organization', str, description="Entreprise (par défaut : toutes celles de l'utilisateur)")


def _orgs(request):
    orgs = scope.organizations_of(request.user)
    org = request.query_params.get('organization')
    return orgs.filter(pk=org) if org else orgs


class _Base(viewsets.GenericViewSet):
    permission_classes = [RoleBasedPermission]
    read_roles = HR_ROLES
    write_roles = ()   # lecture seule


# ───────── Établissements ─────────
class SiteRow(serializers.ModelSerializer):
    organization_name = serializers.CharField(source='operating_company.name', read_only=True)
    employee_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Site
        fields = ['id', 'permanent_code', 'name', 'address', 'city', 'activity', 'organization_name', 'employee_count']


@extend_schema(tags=['RH'], parameters=[ORG_PARAM])
class SiteListViewSet(mixins.ListModelMixin, _Base):
    serializer_class = SiteRow

    def get_queryset(self):
        qs = Site.objects.filter(operating_company__in=_orgs(self.request), is_active=True).select_related('operating_company') \
            .annotate(employee_count=Count('employees', filter=Q(employees__is_active=True), distinct=True)).order_by('name')
        q = self.request.query_params.get('q')
        return qs.filter(Q(name__icontains=q) | Q(city__icontains=q) | Q(permanent_code__icontains=q)) if q else qs


# ───────── Rapports publiés ─────────
class ReportRow(serializers.ModelSerializer):
    site_name = serializers.CharField(source='mission_site.site.name')
    site_code = serializers.CharField(source='mission_site.site.permanent_code')
    mission_reference = serializers.CharField(source='mission.reference')
    formats = serializers.SerializerMethodField()

    class Meta:
        model = Report
        fields = ['id', 'title', 'site_name', 'site_code', 'mission_reference', 'version_no', 'cutoff_date', 'published_at', 'formats']

    def get_formats(self, obj) -> list:
        return sorted({f.format for f in obj.files.all() if f.format in ('PDF', 'DOCX')})


@extend_schema(tags=['RH'], parameters=[ORG_PARAM])
class PublishedReportViewSet(mixins.ListModelMixin, _Base):
    """Rapports de site publiés (dernière édition) des établissements de l'entreprise. Ni brouillons, ni éditions remplacées, ni synthèses de groupe."""

    serializer_class = ReportRow

    def get_queryset(self):
        return Report.objects.filter(kind=ReportKind.SITE, status=ReportStatus.PUBLISHED, mission_site__site__operating_company__in=_orgs(self.request)) \
            .select_related('mission', 'mission_site__site').prefetch_related('files').order_by('-published_at')

    @extend_schema(parameters=[OpenApiParameter('fmt', str, description='pdf | docx')], responses={200: bytes})
    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        r = self.get_object()
        fmt = (request.query_params.get('fmt') or 'pdf').upper()
        if fmt not in ('PDF', 'DOCX'):
            raise ValidationError({'fmt': 'pdf ou docx.'})
        f = r.files.filter(format=fmt).order_by('-created_at').first()
        if f is None:
            raise DomainError('Fichier introuvable.', 'not_found', status_code=404)
        audit.record(audit.Action.DOWNLOAD_SENSITIVE, actor=request.user, request=request, obj=r, after={'format': fmt, 'status': r.status, 'via': 'hr'})
        resp = FileResponse(f.file.open('rb'), content_type='application/pdf' if fmt == 'PDF' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        resp['Content-Disposition'] = f'attachment; filename="{r.mission.reference}-{r.mission_site.site.permanent_code}-ed{r.version_no}.{fmt.lower()}"'
        resp['Cache-Control'] = 'private, no-store'
        return resp


# ───────── Plan d'actions ─────────
class ActionRow(serializers.ModelSerializer):
    site_name = serializers.CharField(source='mission_site.site.name')
    due = serializers.SerializerMethodField()
    is_overdue = serializers.SerializerMethodField()
    status_label = serializers.CharField(source='get_status_display')

    class Meta:   # pas de budget, d'obstacle, de mesure conservatoire ni de motif d'annulation
        model = Action
        fields = ['id', 'code', 'site_name', 'priority', 'expected_result', 'responsible', 'status', 'status_label', 'issued_on', 'due', 'is_overdue', 'closed_on']

    def get_due(self, obj):
        return obj.agreed_due or obj.target_due

    def get_is_overdue(self, obj) -> bool:
        return obj.status in OPEN_STATES and (obj.agreed_due or obj.target_due) < timezone.localdate()


@extend_schema(tags=['RH'], parameters=[ORG_PARAM, OpenApiParameter('status', str), OpenApiParameter('priority', str), OpenApiParameter('overdue', bool)])
class ActionPlanViewSet(mixins.ListModelMixin, _Base):
    serializer_class = ActionRow

    def get_queryset(self):
        qs = Action.objects.filter(mission_site__site__operating_company__in=_orgs(self.request)).exclude(status=ActionStatus.CANCELLED).select_related('mission_site__site')
        p = self.request.query_params
        if p.get('status') == 'open':
            qs = qs.filter(status__in=OPEN_STATES)
        elif p.get('status') == 'closed':
            qs = qs.filter(status=ActionStatus.CLOSED_VERIFIED)
        if p.get('priority'):
            qs = qs.filter(priority=p['priority'])
        if p.get('overdue') in ('1', 'true'):
            today = timezone.localdate()
            qs = qs.filter(status__in=OPEN_STATES).filter(Q(agreed_due__lt=today) | Q(agreed_due__isnull=True, target_due__lt=today))
        return qs.order_by('priority', 'target_due')


# ───────── Tableau de bord RH ─────────
@extend_schema(tags=['RH'], parameters=[ORG_PARAM], responses={200: dict})
class HrDashboardViewSet(_Base):
    """Effectifs, comptes de connexion et synthèse du suivi (rapports publiés, actions) de l'entreprise."""

    pagination_class = None

    def list(self, request):
        orgs = _orgs(request)
        today = timezone.localdate()
        emps = Employee.objects.filter(organization__in=orgs)
        active = emps.filter(is_active=True)
        by = lambda field: [{'label': r[field] or 'Non précisé', 'count': r['n']} for r in active.values(field).annotate(n=Count('id')).order_by('-n')]  # noqa: E731
        by_site = [{'label': r['site__name'] or 'Non précisé', 'count': r['n']} for r in active.values('site__name').annotate(n=Count('id')).order_by('-n')]
        acts = Action.objects.filter(mission_site__site__operating_company__in=orgs).exclude(status=ActionStatus.CANCELLED)
        open_acts = acts.filter(status__in=OPEN_STATES)
        overdue = open_acts.filter(Q(agreed_due__lt=today) | Q(agreed_due__isnull=True, target_due__lt=today))
        return Response({
            'employees': {
                'active': active.count(), 'left': emps.filter(is_active=False).count(), 'hired_last_12_months': active.filter(hire_date__gte=today - timedelta(days=365)).count(),
                'with_account': active.filter(user__isnull=False).count(), 'without_account': active.filter(user__isnull=True).count(),
                'without_email': active.filter(email='').count(),
            },
            'by_site': by_site, 'by_department': by('department'),
            'sites': Site.objects.filter(operating_company__in=orgs, is_active=True).count(),
            'reports_published': Report.objects.filter(kind=ReportKind.SITE, status=ReportStatus.PUBLISHED, mission_site__site__operating_company__in=orgs).count(),
            'actions': {'open': open_acts.count(), 'overdue': overdue.count(), 'p1_open': open_acts.filter(priority='P1').count(), 'closed': acts.filter(status=ActionStatus.CLOSED_VERIFIED).count()},
        })

