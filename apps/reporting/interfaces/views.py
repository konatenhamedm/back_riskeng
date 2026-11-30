from django.http import FileResponse, HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.common.permissions import IsActiveStaff, RoleBasedPermission
from apps.common.roles import ADMIN_ROLES, REVIEW_ROLES, Role
from apps.missions.application import access
from apps.missions.infrastructure.models import Mission, MissionSite
from apps.reporting.application import use_cases as uc
from apps.reporting.application.group_snapshot import perimeter
from apps.reporting.infrastructure.models import Report, ReportFile, ReportKind, ReportStatus, ReportTemplate, Stamp

from . import serializers as s

FORMATS = {'docx': ('DOCX', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'), 'pdf': ('PDF', 'application/pdf'),
           'docx_returned': ('DOCX_RETURNED', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')}


def qs():
    return Report.objects.select_related('mission', 'mission_site__site', 'mission_site__mission', 'author', 'validator', 'template').prefetch_related('files', 'report_sites__mission_site__site')


@extend_schema(tags=['Rapports'])
class ReportViewSet(viewsets.GenericViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = s.ReportSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def _get(self, request, pk) -> Report:
        r = get_object_or_404(qs(), pk=pk)
        if not uc.can_view(request.user, r):
            raise DomainError("Accès refusé : ce rapport ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return r

    def _out(self, request, r: Report, code=status.HTTP_200_OK):
        return Response(s.ReportSerializer(qs().get(pk=r.pk), context={'request': request}).data, status=code)

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ('mission', 'mission_site', 'kind', 'status')], responses=s.ReportSerializer(many=True))
    def list(self, request):
        u = request.user
        visible_sites = access.visible_mission_sites(u).values('pk')
        q = qs().filter(mission_site__in=visible_sites)
        if u.role in (Role.ADMIN, Role.REVIEWER):
            group = qs().filter(kind=ReportKind.GROUP)
            group = group if u.role == Role.ADMIN else group.filter(mission__manager=u)
            q = q | group
        p = request.query_params
        for f in ('mission', 'mission_site', 'kind', 'status'):
            if p.get(f):
                q = q.filter(**{f: p[f]})
        page = self.paginate_queryset(q.order_by('-created_at'))
        return self.get_paginated_response(s.ReportSerializer(page, many=True, context={'request': request}).data)

    @extend_schema(request=s.CreateReportSerializer, responses=s.ReportSerializer)
    def create(self, request):
        data = s.CreateReportSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        ms = mission = None
        if v['kind'] == 'SITE':
            if not v.get('mission_site'):
                raise ValidationError({'mission_site': 'Obligatoire.'})
            ms = get_object_or_404(MissionSite.objects.select_related('mission'), pk=v['mission_site'])
            if not access.can_view_mission_site(request.user, ms):
                raise DomainError("Accès refusé : ce dossier ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        else:
            if not v.get('mission'):
                raise ValidationError({'mission': 'Obligatoire.'})
            mission = get_object_or_404(Mission, pk=v['mission'])
        r = uc.CreateReportUseCase().execute(actor=request.user, kind=v['kind'], mission=mission, mission_site=ms, template=v.get('template'), cutoff_date=v.get('cutoff_date'),
                                             options=dict(v.get('options') or {}), title=v.get('title', ''), request=request)
        return self._out(request, r, status.HTTP_201_CREATED)

    @extend_schema(responses=s.ReportSerializer)
    def retrieve(self, request, pk=None):
        return self._out(request, self._get(request, pk))

    @extend_schema(request=s.UpdateReportSerializer, responses=s.ReportSerializer)
    def partial_update(self, request, pk=None):
        r = self._get(request, pk)
        data = s.UpdateReportSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)
        r = uc.UpdateReportUseCase().execute(r, actor=request.user, editorial=v.get('editorial'), title=v.get('title'), cutoff_date=v.get('cutoff_date'),
                                             options=dict(v['options']) if 'options' in v else None, template=v.get('template'))
        return self._out(request, r)

    @extend_schema(request=None, responses=s.ReportSerializer)
    @action(detail=True, methods=['post'])
    def refresh(self, request, pk=None):
        return self._out(request, uc.RefreshReportUseCase().execute(self._get(request, pk), actor=request.user))

    @extend_schema(request=None, responses=s.ReportSerializer)
    @action(detail=True, methods=['post'])
    def publish(self, request, pk=None):
        return self._out(request, uc.PublishReportUseCase().execute(self._get(request, pk), actor=request.user, request=request))

    @extend_schema(parameters=[OpenApiParameter('fmt', str, description='docx | pdf | docx_returned'), OpenApiParameter('preview', bool, description='1 : affichage dans le lecteur PDF (non téléchargé)')], responses={200: bytes})
    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        """Édition publiée : fichiers figés à la publication. Brouillon : généré à la volée (filigrane « BROUILLON », sans cachets)."""
        r = self._get(request, pk)
        key = (request.query_params.get('fmt') or 'pdf').lower()
        if key not in FORMATS:
            raise ValidationError({'fmt': 'docx, pdf ou docx_returned.'})
        fmt, mime = FORMATS[key]
        preview = request.query_params.get('preview') in ('1', 'true')
        audit.record(audit.Action.DOWNLOAD_SENSITIVE, actor=request.user, request=request, obj=r, after={'format': fmt, 'status': r.status, 'preview': preview})
        name = f"{r.mission.reference}-{'GROUPE' if r.kind == 'GROUP' else r.mission_site.site.permanent_code}-{'ed' + str(r.version_no) if r.version_no else 'brouillon'}"
        if r.status == ReportStatus.DRAFT:
            if fmt == 'DOCX_RETURNED':
                raise DomainError('Aucun Word déposé pour un brouillon.', 'not_found', status_code=404)
            data = uc.render(r, fmt)
            resp = HttpResponse(data, content_type=mime)
        else:
            f = r.files.filter(format=fmt).order_by('-created_at').first()
            if f is None:
                raise DomainError('Fichier introuvable.', 'not_found', status_code=404)
            resp = FileResponse(f.file.open('rb'), content_type=mime)
            resp['X-Checksum-SHA256'] = f.sha256
        resp['Content-Disposition'] = f'{"inline" if preview and fmt == "PDF" else "attachment"}; filename="{name}.{"docx" if "DOCX" in fmt else "pdf"}"'
        resp['Cache-Control'] = 'private, no-store'
        return resp

    @extend_schema(request=s.DepositSerializer, responses=s.FileSerializer)
    @action(detail=True, methods=['post'])
    def deposit(self, request, pk=None):
        data = s.DepositSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        f = uc.DepositReturnedDocxUseCase().execute(self._get(request, pk), actor=request.user, upload=data.validated_data['file'], note=data.validated_data.get('note', ''), request=request)
        return Response(s.FileSerializer(f).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=['Rapports'], parameters=[OpenApiParameter('mission', str, required=True)])
class PerimeterView(APIView):
    """État du périmètre d'une mission : sites inclus (publiés) et en attente — avant de générer une synthèse."""

    permission_classes = [IsActiveStaff]

    def get(self, request):
        mission = get_object_or_404(Mission, pk=request.query_params.get('mission'))
        u = request.user
        if not (u.role == Role.ADMIN or (u.role == Role.REVIEWER and mission.manager_id == u.id)):
            raise DomainError('Réservé au responsable de la mission.', 'forbidden', status_code=403)
        rows = [{'mission_site': str(p['mission_site'].pk), 'site': p['mission_site'].site.name, 'status': p['mission_site'].status, 'state': p['state'],
                 'retained_version': p['report'].version_no if p['report'] else None} for p in perimeter(mission)]
        inc = [r['site'] for r in rows if r['state'] == 'INCLUDED']
        pend = [r['site'] for r in rows if r['state'] == 'PENDING']
        return Response({'sites': rows, 'included': inc, 'pending': pend, 'is_partial': bool(pend), 'can_generate': bool(inc)})


@extend_schema(tags=['Rapports'])
class TemplateViewSet(viewsets.ModelViewSet):
    queryset = ReportTemplate.objects.all()
    serializer_class = s.TemplateSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = REVIEW_ROLES
    write_roles = ADMIN_ROLES
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    pagination_class = None
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def get_queryset(self):
        for k in ReportKind.values:
            uc.default_template(k)       # un modèle standard existe toujours
        return ReportTemplate.objects.all()

    def _single_default(self, t: ReportTemplate):
        if t.is_default:
            ReportTemplate.objects.filter(kind=t.kind).exclude(pk=t.pk).update(is_default=False)

    def perform_create(self, serializer):
        t = serializer.save(sections=serializer.validated_data.get('sections') or list(__import__('apps.reporting.infrastructure.models', fromlist=['ALL_SECTIONS']).ALL_SECTIONS))
        self._single_default(t)

    def perform_update(self, serializer):
        self._single_default(serializer.save())

    @extend_schema(request=s.BaseDocxSerializer, responses=s.TemplateSerializer)
    @action(detail=True, methods=['post'], url_path='base-docx')
    def base_docx(self, request, pk=None):
        """Modèle Word du cabinet : ses styles, en-têtes et pieds de page servent de base au document généré."""
        t = self.get_object()
        data = s.BaseDocxSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if t.base_docx:
            t.base_docx.delete(save=False)
        t.base_docx.save(f'{t.pk}.docx', data.validated_data['file'], save=True)
        return Response(s.TemplateSerializer(t).data)

    @extend_schema(request=None, responses=s.TemplateSerializer)
    @base_docx.mapping.delete
    def remove_base_docx(self, request, pk=None):
        t = self.get_object()
        if t.base_docx:
            t.base_docx.delete(save=False)
            t.base_docx = None
            t.save()
        return Response(s.TemplateSerializer(t).data)

    def perform_destroy(self, instance):
        if instance.reports.exists():
            raise DomainError('Ce modèle a servi à des rapports : désactivez-le plutôt.', 'template_in_use', status_code=409)
        instance.delete()


@extend_schema(tags=['Rapports'])
class StampViewSet(viewsets.ModelViewSet):
    queryset = Stamp.objects.select_related('user')
    serializer_class = s.StampSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = ADMIN_ROLES
    write_roles = ADMIN_ROLES
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    pagination_class = None
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def perform_create(self, serializer):
        # en multipart, DRF lit un booléen absent comme « faux » : un nouveau cachet est actif par défaut
        serializer.save(is_active=str(self.request.data.get('is_active', 'true')).lower() not in ('false', '0'))

    @action(detail=True, methods=['get'])
    def image(self, request, pk=None):
        st = self.get_object()
        return FileResponse(st.image.open('rb'), content_type='image/png')
