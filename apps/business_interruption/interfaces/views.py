from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.business_interruption.application import use_cases as uc
from apps.business_interruption.infrastructure.models import InsuranceMargin, Scenario, ScenarioKind, ScenarioPeriod
from apps.common.exceptions import DomainError
from apps.common.permissions import IsActiveStaff
from apps.common.roles import Role
from apps.formulas.application.service import Registry
from apps.inspections.interfaces.views import scoped_site
from apps.missions.application import access
from apps.missions.infrastructure.models import Mission

from . import serializers as s

SITE = OpenApiParameter('mission_site', str, required=True)


def ctx(request):
    return {'request': request, 'registry': Registry.load()}


def can_view_scenario(user, sc: Scenario) -> bool:
    if sc.kind == ScenarioKind.COMMON:
        return user.role == Role.ADMIN or (user.role == Role.REVIEWER and sc.mission.manager_id == user.id)   # jamais exposé au terrain
    return access.can_view_mission_site(user, sc.mission_site)


@extend_schema(tags=['Interruption d’exploitation'])
class MarginViewSet(viewsets.ViewSet):
    permission_classes = [IsActiveStaff]

    @extend_schema(parameters=[SITE], responses=s.MarginSerializer)
    def list(self, request):
        ms = scoped_site(request)
        m = InsuranceMargin.objects.filter(mission_site=ms).first()
        return Response(s.MarginSerializer(m, context=ctx(request)).data if m else {'mission_site': str(ms.pk), 'report': {'margin': None, 'rate': None}})

    @extend_schema(parameters=[SITE], request=s.MarginSerializer, responses=s.MarginSerializer)
    def create(self, request):
        ms = scoped_site(request, request.data.get('mission_site') or request.query_params.get('mission_site'))
        data = s.MarginSerializer(data=request.data, partial=True, context=ctx(request))
        data.is_valid(raise_exception=True)
        m = uc.SaveMarginUseCase().execute(ms=ms, actor=request.user, **data.validated_data)
        return Response(s.MarginSerializer(m, context=ctx(request)).data)


@extend_schema(tags=['Interruption d’exploitation'])
class ScenarioViewSet(viewsets.ViewSet):
    permission_classes = [IsActiveStaff]

    def _get(self, request, pk) -> Scenario:
        sc = get_object_or_404(Scenario.objects.select_related('mission', 'mission_site__mission').prefetch_related('periods', 'sites'), pk=pk)
        if not can_view_scenario(request.user, sc):
            raise DomainError("Accès refusé : ce scénario ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return sc

    @extend_schema(parameters=[OpenApiParameter('mission_site', str), OpenApiParameter('mission', str)], responses=s.ScenarioSerializer(many=True))
    def list(self, request):
        """Scénarios d'un site (`mission_site`) ou scénarios communs d'une mission (`mission`)."""
        qs = Scenario.objects.select_related('mission', 'mission_site__mission').prefetch_related('periods', 'sites')
        if request.query_params.get('mission_site'):
            qs = qs.filter(mission_site=scoped_site(request))
        elif request.query_params.get('mission'):
            mission = get_object_or_404(Mission, pk=request.query_params['mission'])
            qs = qs.filter(mission=mission, kind=ScenarioKind.COMMON)
            if not (request.user.role == Role.ADMIN or (request.user.role == Role.REVIEWER and mission.manager_id == request.user.id)):
                raise DomainError('Réservé au responsable de la mission.', 'forbidden', status_code=403)
        else:
            raise ValidationError({'mission_site': 'Paramètre obligatoire (ou mission pour les scénarios communs).'})
        return Response(s.ScenarioSerializer(qs, many=True, context=ctx(request)).data)

    @extend_schema(request=s.ScenarioSerializer, responses=s.ScenarioSerializer)
    def create(self, request):
        data = s.ScenarioSerializer(data=request.data, context=ctx(request))
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)
        sites = v.pop('sites', None)
        ms = v.pop('mission_site', None)
        mission = None
        if v.get('kind') == ScenarioKind.COMMON:
            mission = get_object_or_404(Mission, pk=request.data.get('mission'))
        else:
            if ms is None:
                raise ValidationError({'mission_site': 'Obligatoire pour un scénario individualisé.'})
            ms = scoped_site(request, str(ms.pk))
        sc = uc.SaveScenarioUseCase().execute(actor=request.user, mission=mission, mission_site=ms, sites=sites, **v)
        return Response(s.ScenarioSerializer(self._get(request, sc.pk), context=ctx(request)).data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, pk=None):
        return Response(s.ScenarioSerializer(self._get(request, pk), context=ctx(request)).data)

    @extend_schema(request=s.ScenarioSerializer, responses=s.ScenarioSerializer)
    def partial_update(self, request, pk=None):
        sc = self._get(request, pk)
        data = s.ScenarioSerializer(sc, data=request.data, partial=True, context=ctx(request))
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)
        sites = v.pop('sites', None)
        v.pop('mission_site', None)
        uc.SaveScenarioUseCase().execute(actor=request.user, instance=sc, sites=sites, **v)
        return Response(s.ScenarioSerializer(self._get(request, pk), context=ctx(request)).data)

    def destroy(self, request, pk=None):
        sc = self._get(request, pk)
        uc.assert_scenario_editable(request.user, sc)
        sc.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses=s.ScenarioSerializer)
    @action(detail=True, methods=['post'])
    def validate(self, request, pk=None):
        uc.ValidateScenarioUseCase().execute(actor=request.user, sc=self._get(request, pk), request=request)
        return Response(s.ScenarioSerializer(self._get(request, pk), context=ctx(request)).data)

    @extend_schema(request=s.PeriodSerializer, responses=s.ScenarioSerializer)
    @action(detail=True, methods=['post'])
    def periods(self, request, pk=None):
        sc = self._get(request, pk)
        data = s.PeriodSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        uc.SavePeriodUseCase().execute(actor=request.user, scenario=sc, **data.validated_data)
        return Response(s.ScenarioSerializer(self._get(request, pk), context=ctx(request)).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=['Interruption d’exploitation'])
class PeriodViewSet(viewsets.ViewSet):
    permission_classes = [IsActiveStaff]

    def _get(self, request, pk) -> ScenarioPeriod:
        p = get_object_or_404(ScenarioPeriod.objects.select_related('scenario__mission', 'scenario__mission_site__mission'), pk=pk)
        if not can_view_scenario(request.user, p.scenario):
            raise DomainError("Accès refusé.", 'out_of_scope', status_code=403)
        return p

    @extend_schema(request=s.PeriodSerializer, responses=s.ScenarioSerializer)
    def partial_update(self, request, pk=None):
        p = self._get(request, pk)
        data = s.PeriodSerializer(p, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        uc.SavePeriodUseCase().execute(actor=request.user, scenario=p.scenario, instance=p, **data.validated_data)
        sc = Scenario.objects.prefetch_related('periods', 'sites').select_related('mission', 'mission_site__mission').get(pk=p.scenario_id)
        return Response(s.ScenarioSerializer(sc, context=ctx(request)).data)

    def destroy(self, request, pk=None):
        uc.DeletePeriodUseCase().execute(actor=request.user, period=self._get(request, pk))
        return Response(status=status.HTTP_204_NO_CONTENT)
