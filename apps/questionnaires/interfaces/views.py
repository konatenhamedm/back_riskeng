from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.common.permissions import RoleBasedPermission
from apps.common.roles import ADMIN_ROLES, ALL_ROLES
from apps.questionnaires.application import use_cases as uc
from apps.questionnaires.infrastructure.models import ActivityModule, Question, QuestionnaireVersion, Theme

from . import serializers as s


class CatalogueViewSet(viewsets.ModelViewSet):
    """Catalogue : lecture pour tous les profils, écriture réservée à l'administrateur du cabinet (modèles)."""

    permission_classes = [RoleBasedPermission]
    read_roles = ALL_ROLES
    write_roles = ADMIN_ROLES
    pagination_class = None


@extend_schema(tags=['Catalogue'])
class ThemeViewSet(CatalogueViewSet):
    queryset = Theme.objects.all()
    serializer_class = s.ThemeSerializer


@extend_schema(tags=['Catalogue'])
class ActivityModuleViewSet(CatalogueViewSet):
    queryset = ActivityModule.objects.all()
    serializer_class = s.ActivityModuleSerializer


@extend_schema(tags=['Catalogue'])
class VersionViewSet(CatalogueViewSet):
    serializer_class = s.VersionSerializer
    http_method_names = ['get', 'post', 'patch', 'head', 'options']

    def get_queryset(self):
        return QuestionnaireVersion.objects.annotate(question_count=Count('questions'))

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = uc.CreateVersionUseCase().execute(name=data.validated_data['name'], notes=data.validated_data.get('notes', ''), copy_from=data.validated_data.get('copy_from'))
        return Response(self.get_serializer(self.get_queryset().get(pk=v.pk)).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        v = self.get_object()
        uc.ensure_editable(v)
        return super().partial_update(request, *args, **kwargs)

    @extend_schema(request=None, responses=s.VersionSerializer)
    @action(detail=True, methods=['post'])
    def publish(self, request, pk=None):
        v = uc.PublishVersionUseCase().execute(self.get_object(), actor=request.user, request=request)
        return Response(self.get_serializer(self.get_queryset().get(pk=v.pk)).data)

    @extend_schema(request=None, responses=s.VersionSerializer)
    @action(detail=True, methods=['post'])
    def archive(self, request, pk=None):
        v = uc.ArchiveVersionUseCase().execute(self.get_object())
        return Response(self.get_serializer(self.get_queryset().get(pk=v.pk)).data)


@extend_schema(tags=['Catalogue'])
class QuestionViewSet(CatalogueViewSet):
    serializer_class = s.QuestionSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Question.objects.select_related('theme', 'module')
        p = self.request.query_params
        if p.get('version'):
            qs = qs.filter(version_id=p['version'])
        if p.get('theme'):
            qs = qs.filter(theme_id=p['theme'])
        if p.get('module'):
            qs = qs.filter(module_id=p['module'])
        if p.get('q'):
            qs = qs.filter(Q(code__icontains=p['q']) | Q(label__icontains=p['q']))
        return qs

    def perform_create(self, serializer):
        uc.ensure_editable(serializer.validated_data['version'])
        serializer.save()

    def perform_update(self, serializer):
        uc.ensure_editable(serializer.instance.version)
        if 'version' in serializer.validated_data and serializer.validated_data['version'] != serializer.instance.version:
            uc.ensure_editable(serializer.validated_data['version'])
        serializer.save()

    def perform_destroy(self, instance):
        uc.ensure_editable(instance.version)
        instance.delete()
