from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.common.exceptions import DomainError
from apps.common.permissions import IsActiveStaff
from apps.formulas.application.service import Registry
from apps.inspections.interfaces.views import scoped_site
from apps.missions.application import access
from apps.valuation.application import calc as vcalc
from apps.valuation.application import use_cases as uc
from apps.valuation.infrastructure.models import Building, Equipment, StockItem

from . import serializers as s

SITE = OpenApiParameter('mission_site', str, required=True)


class InventoryViewSet(viewsets.ViewSet):
    permission_classes = [IsActiveStaff]
    model = None
    serializer = None

    def _ctx(self, request):
        return {'request': request, 'registry': Registry.load()}

    def _get(self, request, pk):
        obj = get_object_or_404(self.model.objects.select_related('mission_site__mission', 'zone'), pk=pk)
        if not access.can_view_mission_site(request.user, obj.mission_site):
            raise DomainError("Accès refusé : ce dossier ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return obj

    @extend_schema(parameters=[SITE])
    def list(self, request):
        ms = scoped_site(request)
        return Response(self.serializer(self.model.objects.filter(mission_site=ms).select_related('zone'), many=True, context=self._ctx(request)).data)

    def create(self, request):
        ms = scoped_site(request, request.data.get('mission_site'))
        data = self.serializer(data=request.data, context=self._ctx(request))
        data.is_valid(raise_exception=True)
        obj = uc.SaveLineUseCase().execute(ms=ms, actor=request.user, model=self.model, **data.validated_data)
        return Response(self.serializer(obj, context=self._ctx(request)).data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, pk=None):
        return Response(self.serializer(self._get(request, pk), context=self._ctx(request)).data)

    def partial_update(self, request, pk=None):
        obj = self._get(request, pk)
        data = self.serializer(obj, data=request.data, partial=True, context=self._ctx(request))
        data.is_valid(raise_exception=True)
        obj = uc.SaveLineUseCase().execute(ms=obj.mission_site, actor=request.user, model=self.model, instance=obj, **data.validated_data)
        return Response(self.serializer(obj, context=self._ctx(request)).data)

    def destroy(self, request, pk=None):
        uc.DeleteLineUseCase().execute(obj=self._get(request, pk), actor=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=['Capitaux'])
class BuildingViewSet(InventoryViewSet):
    model, serializer = Building, s.BuildingSerializer


@extend_schema(tags=['Capitaux'])
class EquipmentViewSet(InventoryViewSet):
    model, serializer = Equipment, s.EquipmentSerializer


@extend_schema(tags=['Capitaux'])
class StockViewSet(InventoryViewSet):
    model, serializer = StockItem, s.StockSerializer


@extend_schema(tags=['Capitaux'])
class CapitalViewSet(viewsets.ViewSet):
    """Rapprochement déclaré / évalué par catégorie, avec écarts calculés par les formules en vigueur."""

    permission_classes = [IsActiveStaff]
    lookup_value_regex = '[A-Z_]+'

    @extend_schema(parameters=[SITE])
    def list(self, request):
        ms = scoped_site(request)
        return Response(vcalc.reconcile(Registry.load(), ms))

    @extend_schema(parameters=[SITE], request=s.ReconciliationWriteSerializer)
    def partial_update(self, request, pk=None):
        ms = scoped_site(request)
        data = s.ReconciliationWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        uc.SaveReconciliationUseCase().execute(ms=ms, category=pk, actor=request.user, **data.validated_data)
        return Response(vcalc.reconcile(Registry.load(), ms))

    @extend_schema(parameters=[SITE], request=None)
    @action(detail=True, methods=['post'])
    def validate(self, request, pk=None):
        ms = scoped_site(request)
        uc.ValidateCapitalUseCase().execute(ms=ms, category=pk, actor=request.user, request=request)
        return Response(vcalc.reconcile(Registry.load(), ms))
