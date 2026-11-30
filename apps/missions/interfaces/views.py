from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.common.permissions import RoleBasedPermission
from apps.common.roles import ADMIN_ROLES, ALL_ROLES, Role
from apps.missions.application import access
from apps.missions.application import use_cases as uc
from apps.missions.application.questions import applicable_questions
from apps.questionnaires.interfaces.serializers import QuestionSerializer
from apps.missions.infrastructure.models import Mission, MissionSite, MissionStatus, PriorityScale, SiteStatus

from . import serializers as s
from .permissions import MissionPermission, MissionSitePermission


@extend_schema(tags=['Missions'])
class PriorityScaleViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    queryset = PriorityScale.objects.prefetch_related('levels')
    serializer_class = s.PriorityScaleSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = ALL_ROLES
    write_roles = ADMIN_ROLES
    http_method_names = ['get', 'post', 'patch', 'head', 'options']
    pagination_class = None


@extend_schema(tags=['Missions'])
class MissionViewSet(viewsets.ModelViewSet):
    serializer_class = s.MissionSerializer
    permission_classes = [MissionPermission]

    def get_queryset(self):
        base = Mission.objects.select_related('mandant', 'insured', 'manager').prefetch_related('organizations__organization')
        # Liste : périmètre de l'utilisateur. Détail : tout le monde est chargé puis refusé (403) par la permission d'objet.
        if self.action == 'list':
            base = base.filter(pk__in=access.visible_missions(self.request.user).values('pk'))
        qs = base.annotate(site_count=Count('mission_sites', distinct=True),
                           validated_count=Count('mission_sites', filter=Q(mission_sites__status__in=[SiteStatus.VALIDATED, SiteStatus.PUBLISHED]), distinct=True)).order_by('-start_date', 'reference')
        p = self.request.query_params
        if p.get('status'):
            qs = qs.filter(status=p['status'])
        if p.get('q'):
            qs = qs.filter(Q(reference__icontains=p['q']) | Q(object__icontains=p['q']) | Q(mandant__name__icontains=p['q']) | Q(insured__name__icontains=p['q']))
        return qs

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)
        if request.user.role == Role.REVIEWER:
            v['manager'] = request.user  # un responsable ouvre ses propres missions
        mission = uc.CreateMissionUseCase().execute(organizations=v.pop('organizations', []), actor=request.user, request=request, **v)
        return Response(self.get_serializer(self.get_queryset().get(pk=mission.pk)).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        mission = self.get_object()
        data = self.get_serializer(mission, data=request.data, partial=kwargs.get('partial', False))
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)
        if request.user.role == Role.REVIEWER:
            v.pop('manager', None)
        if v.get('reference') == '':
            v.pop('reference')
        if 'priority_scale' in v and v['priority_scale'] is None:
            v.pop('priority_scale')
        uc.UpdateMissionUseCase().execute(mission, organizations=v.pop('organizations', None), **v)
        return Response(self.get_serializer(self.get_queryset().get(pk=mission.pk)).data)

    @extend_schema(request=s.DuplicateSerializer, responses=s.MissionSerializer)
    @action(detail=True, methods=['post'])
    def duplicate(self, request, pk=None):
        mission = self.get_object()
        data = s.DuplicateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        new = uc.DuplicateMissionUseCase().execute(mission, actor=request.user, request=request, **data.validated_data)
        return Response(self.get_serializer(self.get_queryset().get(pk=new.pk)).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=s.MissionSerializer)
    @action(detail=True, methods=['post'])
    def activate(self, request, pk=None):
        mission = self.get_object()
        mission.status = MissionStatus.ACTIVE
        mission.save(update_fields=['status', 'updated_at'])
        return Response(self.get_serializer(self.get_queryset().get(pk=mission.pk)).data)

    @extend_schema(request=None, responses=s.MissionSerializer)
    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        mission = self.get_object()
        mission.status = MissionStatus.CLOSED
        mission.save(update_fields=['status', 'updated_at'])
        return Response(self.get_serializer(self.get_queryset().get(pk=mission.pk)).data)

    @extend_schema(request=s.MissionSiteSerializer, responses=s.MissionSiteSerializer(many=True))
    @action(detail=True, methods=['get', 'post'], url_path='sites')
    def sites(self, request, pk=None):
        mission = self.get_object()  # GET : périmètre de lecture ; POST : droit de gestion (MissionPermission)
        if request.method == 'POST':
            data = s.MissionSiteSerializer(data=request.data, context={'request': request})
            data.is_valid(raise_exception=True)
            ms = uc.AddSiteToMissionUseCase().execute(mission, site=data.validated_data['site'], engineer=data.validated_data.get('engineer'),
                                                      questionnaire_version=data.validated_data.get('questionnaire_version'),
                                                      activity_modules=data.validated_data.get('activity_modules', []),
                                                      actor=request.user, request=request)
            return Response(s.MissionSiteSerializer(ms, context={'request': request}).data, status=status.HTTP_201_CREATED)
        qs = access.visible_mission_sites(request.user).filter(mission=mission).select_related('site__operating_company', 'engineer', 'mission') \
            .annotate(visit_count=Count('visits')).order_by('site__name', 'pk')
        return Response(s.MissionSiteSerializer(qs, many=True, context={'request': request}).data)

    @extend_schema(request=s.SiteDependencySerializer, responses=s.SiteDependencySerializer(many=True))
    @action(detail=True, methods=['get', 'post'], url_path='dependencies')
    def dependencies(self, request, pk=None):
        mission = self.get_object()
        if request.method == 'POST':
            data = s.SiteDependencySerializer(data=request.data)
            data.is_valid(raise_exception=True)
            dep = uc.CreateDependencyUseCase().execute(mission, **data.validated_data)
            return Response(s.SiteDependencySerializer(dep).data, status=status.HTTP_201_CREATED)
        if request.user.role == Role.ENGINEER:  # les dépendances inter-sites ne sont pas exposées au terrain
            return Response([])
        return Response(s.SiteDependencySerializer(mission.dependencies.select_related('from_site', 'to_site'), many=True).data)


@extend_schema(tags=['Dossiers de site'])
class MissionSiteViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    serializer_class = s.MissionSiteSerializer
    permission_classes = [MissionSitePermission]
    http_method_names = ['get', 'patch', 'delete', 'post', 'head', 'options']

    def get_queryset(self):
        base = MissionSite.objects.select_related('site__operating_company', 'engineer', 'mission__manager')
        if self.action == 'list':  # liste filtrée au périmètre ; détail : 403 explicite via la permission d'objet
            base = base.filter(pk__in=access.visible_mission_sites(self.request.user).values('pk'))
        qs = base.annotate(visit_count=Count('visits', distinct=True)).order_by('site__name', 'pk')
        p = self.request.query_params
        for f in ('mission', 'status', 'engineer'):
            if p.get(f):
                qs = qs.filter(**{f: p[f]})
        return qs

    def update(self, request, *args, **kwargs):
        ms = self.get_object()
        data = s.MissionSiteSerializer(ms, data=request.data, partial=True, context={'request': request})
        data.is_valid(raise_exception=True)
        if 'engineer' in data.validated_data:
            uc.AssignEngineerUseCase().execute(ms, engineer=data.validated_data['engineer'], actor=request.user, request=request)
        if 'questionnaire_version' in data.validated_data or 'activity_modules' in data.validated_data:
            uc.SetQuestionnaireUseCase().execute(ms, version=data.validated_data.get('questionnaire_version'), modules=data.validated_data.get('activity_modules'))
        if 'selected_in_scope' in data.validated_data:
            ms.selected_in_scope = data.validated_data['selected_in_scope']
            ms.save(update_fields=['selected_in_scope', 'updated_at'])
        return Response(s.MissionSiteSerializer(self.get_queryset().get(pk=ms.pk), context={'request': request}).data)

    def perform_destroy(self, instance):
        uc.RemoveSiteFromMissionUseCase().execute(instance)

    @extend_schema(request=s.TransitionSerializer, responses=s.MissionSiteSerializer)
    @action(detail=True, methods=['post'], permission_classes=[MissionSitePermission])
    def transition(self, request, pk=None):
        ms = self.get_object_for_edit()
        data = s.TransitionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        uc.TransitionSiteUseCase().execute(ms, target=data.validated_data['target'], actor=request.user, request=request)
        return Response(s.MissionSiteSerializer(self.get_queryset().get(pk=ms.pk), context={'request': request}).data)

    def get_object_for_edit(self):
        """Détail accessible à l'ingénieur affecté pour les actions de saisie (la gestion reste réservée au responsable)."""
        ms = generics_get(self)
        return ms

    @extend_schema(responses=QuestionSerializer(many=True))
    @action(detail=True, methods=['get'])
    def questions(self, request, pk=None):
        """Questionnaire figé du dossier (communes + modules retenus) — lisible par l'ingénieur affecté."""
        ms = self.get_object_for_edit()
        return Response(QuestionSerializer(applicable_questions(ms), many=True).data)

    @extend_schema(request=s.VisitSerializer, responses=s.VisitSerializer(many=True))
    @action(detail=True, methods=['get', 'post'])
    def visits(self, request, pk=None):
        ms = self.get_object_for_edit()
        if request.method == 'POST':
            if not access.can_edit_mission_site(request.user, ms):
                from apps.common.exceptions import DomainError
                raise DomainError("Seul l'ingénieur affecté ou le responsable peut saisir une visite.", 'forbidden', status_code=403)
            data = s.VisitSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            v = dict(data.validated_data)
            visit = uc.CreateVisitUseCase().execute(ms, participants=v.pop('participants', []), **v)
            return Response(s.VisitSerializer(visit).data, status=status.HTTP_201_CREATED)
        return Response(s.VisitSerializer(ms.visits.prefetch_related('participants'), many=True).data)


def generics_get(view):
    """get_object() avec lecture seule : vérifie le périmètre d'accès (403 hors affectation) sans exiger le droit de gestion."""
    from rest_framework.generics import get_object_or_404
    ms = get_object_or_404(view.get_queryset(), pk=view.kwargs['pk'])
    if not access.can_view_mission_site(view.request.user, ms):
        from apps.common.exceptions import DomainError
        raise DomainError("Accès refusé : ce dossier ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
    return ms
