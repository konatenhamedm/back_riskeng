from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from django.http import HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import IsActiveStaff
from apps.imports.application.template import TEMPLATE_VERSION, build_template

from apps.common.permissions import RoleBasedPermission
from apps.common.roles import ADMIN_ROLES
from apps.imports.application.use_cases import ApplyImportUseCase, PreviewImportUseCase
from apps.imports.infrastructure.models import ImportJob

from .serializers import ApplySerializer, ImportJobSerializer, UploadSerializer


@extend_schema(tags=['Import'])
class ImportJobViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Reprise du classeur : aperçu (aucune écriture métier) puis application, réservés à l'administrateur."""

    queryset = ImportJob.objects.all()
    serializer_class = ImportJobSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = ADMIN_ROLES
    write_roles = ADMIN_ROLES
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    throttle_scope = 'upload'

    def get_serializer_context(self):
        return {**super().get_serializer_context(), 'with_errors': self.action in ('retrieve', 'create', 'apply')}

    @extend_schema(request=UploadSerializer, responses=ImportJobSerializer)
    def create(self, request):
        data = UploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        job = PreviewImportUseCase().execute(upload=data.validated_data['file'], kind=data.validated_data['kind'], actor=request.user)
        return Response(self.get_serializer(job).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=ApplySerializer, responses=ImportJobSerializer)
    @action(detail=True, methods=['post'])
    def apply(self, request, pk=None):
        data = ApplySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        job = ApplyImportUseCase().execute(self.get_object(), skip_errors=data.validated_data['skip_errors'], actor=request.user, request=request)
        return Response(self.get_serializer(job).data)


@extend_schema(tags=['Import'], responses={200: bytes})
class TemplateDownloadView(APIView):
    """Modèle de classeur à respecter : téléchargeable par tout membre du cabinet."""

    permission_classes = [IsActiveStaff]

    def get(self, request):
        from apps.questionnaires.infrastructure.models import ActivityModule, Theme
        kind = request.query_params.get('kind', 'ALL').upper()
        if kind not in ('ALL', 'CATALOGUE', 'SITES'):
            kind = 'ALL'
        data = build_template(kind, themes=list(Theme.objects.values_list('label', flat=True)), modules=list(ActivityModule.objects.values_list('label', flat=True)))
        resp = HttpResponse(data, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        resp['Content-Disposition'] = f'attachment; filename="RISEING_Modele_Classeur_v{TEMPLATE_VERSION}.xlsx"'
        return resp
