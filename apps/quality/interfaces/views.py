from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import IsActiveStaff
from apps.quality.application import queries as q

PARAMS = [OpenApiParameter(n, str) for n in ('scope', 'mission', 'mission_site', 'engineer', 'theme', 'priority', 'control_status', 'action_status', 'date_from', 'date_to', 'as_of')]


@extend_schema(tags=['Tableaux de bord'], parameters=PARAMS)
class DashboardView(APIView):
    """Vues cabinet / mission / site : contrôles documentés sur applicables (numérateur et dénominateur), actions, capitaux, scénarios."""

    permission_classes = [IsActiveStaff]

    def get(self, request):
        return Response(q.dashboard(request.user, q.parse_filters(request.query_params)))


@extend_schema(tags=['Tableaux de bord'], parameters=[*PARAMS, OpenApiParameter('indicator', str, required=True, description='controls.documented · controls.rating:INSUFFICIENT · actions.status:OPEN · actions.overdue · capitals.BUILDING · scenarios…')])
class DrilldownView(APIView):
    """Les lignes qui composent un indicateur (clic sur un graphique ou un chiffre)."""

    permission_classes = [IsActiveStaff]

    def get(self, request):
        return Response(q.drill(request.user, q.parse_filters(request.query_params), request.query_params.get('indicator', '')))


@extend_schema(tags=['Tableaux de bord'], parameters=PARAMS)
class AnomaliesView(APIView):
    """Contrôle qualité : anomalies à lever, par type et par gravité, avec lien vers la fiche concernée."""

    permission_classes = [IsActiveStaff]

    def get(self, request):
        return Response(q.anomalies(request.user, q.parse_filters(request.query_params)))
