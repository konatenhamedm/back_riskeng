from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status, viewsets
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.common.exceptions import DomainError
from apps.common.permissions import IsActiveStaff
from apps.formulas.application.service import Registry
from apps.inspections.interfaces.views import scoped_site
from apps.missions.application import access
from apps.missions.application.access import assert_can_contribute
from apps.missions.infrastructure.models import MissionSite
from apps.protection.infrastructure.models import ClaimHistory, Interview, ProtectionCheck, WaterAutonomyCheck

from .serializers import ClaimSerializer, InterviewSerializer, ProtectionSerializer, WaterSerializer


@extend_schema(tags=['Protection'])
class WaterViewSet(viewsets.ViewSet):
    permission_classes = [IsActiveStaff]

    def _ctx(self, request):
        return {'request': request, 'registry': Registry.load()}

    def _get(self, request, pk):
        o = get_object_or_404(WaterAutonomyCheck.objects.select_related('mission_site__mission'), pk=pk)
        if not access.can_view_mission_site(request.user, o.mission_site):
            raise DomainError("Accès refusé : ce dossier ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return o

    @extend_schema(parameters=[OpenApiParameter('mission_site', str, required=True)], responses=WaterSerializer(many=True))
    def list(self, request):
        ms = scoped_site(request)
        return Response(WaterSerializer(WaterAutonomyCheck.objects.filter(mission_site=ms), many=True, context=self._ctx(request)).data)

    @extend_schema(request=WaterSerializer, responses=WaterSerializer)
    def create(self, request):
        ms = scoped_site(request, request.data.get('mission_site'))
        assert_can_contribute(request.user, ms)
        data = WaterSerializer(data=request.data, context=self._ctx(request))
        data.is_valid(raise_exception=True)
        o = WaterAutonomyCheck.objects.create(mission_site=ms, **data.validated_data)
        return Response(WaterSerializer(o, context=self._ctx(request)).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=WaterSerializer, responses=WaterSerializer)
    def partial_update(self, request, pk=None):
        o = self._get(request, pk)
        assert_can_contribute(request.user, o.mission_site)
        data = WaterSerializer(o, data=request.data, partial=True, context=self._ctx(request))
        data.is_valid(raise_exception=True)
        for k, v in data.validated_data.items():
            setattr(o, k, v)
        o.save()
        return Response(WaterSerializer(o, context=self._ctx(request)).data)

    def destroy(self, request, pk=None):
        o = self._get(request, pk)
        assert_can_contribute(request.user, o.mission_site)
        o.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class _SiteScopedViewSet(viewsets.ViewSet):
    """CRUD générique d'un relevé rattaché à un dossier : lecture selon l'affectation, écriture réservée à l'ingénieur affecté ou au responsable."""
    permission_classes = [IsActiveStaff]
    model = None
    serializer = None

    def _ms(self, o):
        return o.mission_site

    def _get(self, request, pk):
        o = get_object_or_404(self.model.objects.select_related('mission_site__mission'), pk=pk)
        if not access.can_view_mission_site(request.user, self._ms(o)):
            raise DomainError("Accès refusé : ce dossier ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return o

    def _rows(self, ms):
        return self.model.objects.filter(mission_site=ms)

    def list(self, request):
        ms = scoped_site(request)
        return Response(self.serializer(self._rows(ms), many=True, context={'request': request}).data)

    def _create(self, ms, validated):
        return self.model.objects.create(mission_site=ms, **validated)

    def create(self, request):
        ms = scoped_site(request, request.data.get('mission_site'))
        assert_can_contribute(request.user, ms)
        d = self.serializer(data=request.data, context={'request': request, 'site': ms})
        d.is_valid(raise_exception=True)
        return Response(self.serializer(self._create(ms, d.validated_data), context={'request': request}).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        o = self._get(request, pk)
        assert_can_contribute(request.user, self._ms(o))
        d = self.serializer(o, data=request.data, partial=True, context={'request': request})
        d.is_valid(raise_exception=True)
        for k, v in d.validated_data.items():
            setattr(o, k, v)
        o.save()
        return Response(self.serializer(o, context={'request': request}).data)

    def destroy(self, request, pk=None):
        o = self._get(request, pk)
        assert_can_contribute(request.user, self._ms(o))
        o.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=['Protection'], parameters=[OpenApiParameter('mission_site', str, required=True)])
class ProtectionCheckViewSet(_SiteScopedViewSet):
    model, serializer = ProtectionCheck, ProtectionSerializer


@extend_schema(tags=['Protection'], parameters=[OpenApiParameter('mission_site', str, required=True)])
class InterviewViewSet(_SiteScopedViewSet):
    model, serializer = Interview, InterviewSerializer


@extend_schema(tags=['Protection'], parameters=[OpenApiParameter('mission_site', str, required=True)])
class ClaimViewSet(_SiteScopedViewSet):
    """Historique des sinistres de l'ÉTABLISSEMENT (toutes missions) ; on y accède par un dossier."""
    model, serializer = ClaimHistory, ClaimSerializer

    def _ms(self, o):
        return o.recorded_in or MissionSite.objects.filter(site=o.site).first()

    def _get(self, request, pk):
        o = get_object_or_404(ClaimHistory.objects.select_related('site'), pk=pk)
        if not any(access.can_view_mission_site(request.user, ms) for ms in MissionSite.objects.filter(site=o.site).select_related('mission')):
            raise DomainError("Accès refusé : cet établissement ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return o

    def _rows(self, ms):
        return ClaimHistory.objects.filter(site=ms.site)

    def _create(self, ms, validated):
        return ClaimHistory.objects.create(site=ms.site, recorded_in=ms, **validated)
