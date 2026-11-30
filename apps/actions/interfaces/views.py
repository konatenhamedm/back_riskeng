from datetime import date

from django.db.models import Count, Q, Sum
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.actions.application import use_cases as uc
from apps.actions.domain import rules
from apps.actions.infrastructure.models import Action, ActionStatus
from apps.common.application.idempotency import existing_for_client_id
from apps.common.exceptions import DomainError
from apps.common.permissions import IsActiveStaff
from apps.inspections.interfaces.views import scoped_site
from apps.missions.application import access

from . import serializers as s


def parse_date(raw):
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({'as_of': 'Date invalide (AAAA-MM-JJ).'})


def base_qs():
    return (Action.objects.select_related('mission_site__site', 'mission_site__mission', 'verified_by')
            .prefetch_related('controls__question', 'postponements__author', 'decisions__decided_by', 'mission_site__visits'))


@extend_schema(tags=['Actions'])
class ActionViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsActiveStaff]
    serializer_class = s.ActionSerializer

    def get_serializer_context(self):
        return {**super().get_serializer_context(), 'as_of': parse_date(self.request.query_params.get('as_of'))}

    def _scoped(self):
        return base_qs().filter(mission_site__in=access.visible_mission_sites(self.request.user).values('pk'))

    def get_queryset(self):
        qs = self._scoped()
        p = self.request.query_params
        if p.get('mission_site'):
            qs = qs.filter(mission_site_id=p['mission_site'])
        if p.get('mission'):
            qs = qs.filter(mission_site__mission_id=p['mission'])
        if p.get('status'):
            qs = qs.filter(status__in=p['status'].split(','))
        if p.get('priority'):
            qs = qs.filter(priority__in=p['priority'].split(','))
        if p.get('q'):
            qs = qs.filter(Q(code__icontains=p['q']) | Q(expected_result__icontains=p['q']) | Q(responsible__icontains=p['q']) | Q(mission_site__site__name__icontains=p['q']))
        if p.get('overdue') in ('1', 'true', 'True'):
            as_of = parse_date(p.get('as_of')) or uc.today()
            qs = qs.filter(status__in=rules.ACTIVE).filter(Q(agreed_due__lt=as_of) | Q(agreed_due__isnull=True, target_due__lt=as_of))
        return qs.order_by('priority', 'target_due', 'code')

    def _get(self, request, pk) -> Action:
        a = get_object_or_404(base_qs(), pk=pk)
        if not access.can_view_mission_site(request.user, a.mission_site):
            raise DomainError("Accès refusé : cette action ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return a

    def _out(self, request, a: Action, code=status.HTTP_200_OK):
        return Response(s.ActionSerializer(base_qs().get(pk=a.pk), context=self.get_serializer_context()).data, status=code)

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ('mission_site', 'mission', 'status', 'priority', 'overdue', 'q', 'as_of')])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(responses=s.ActionSerializer)
    def retrieve(self, request, pk=None):
        return self._out(request, self._get(request, pk))

    @extend_schema(request=s.ActionCreateSerializer, responses=s.ActionSerializer)
    def create(self, request):
        data = s.ActionCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)
        ms = scoped_site(request, str(v.pop('mission_site')))
        prior = existing_for_client_id(Action, v.get('id'), lambda o: o.mission_site_id == ms.pk)
        if prior:
            return self._out(request, prior)
        a = uc.CreateActionUseCase().execute(actor=request.user, ms=ms, controls=v.pop('controls', []), request=request, **v)
        return self._out(request, a, status.HTTP_201_CREATED)

    @extend_schema(request=s.ActionWriteSerializer, responses=s.ActionSerializer)
    def partial_update(self, request, pk=None):
        a = self._get(request, pk)
        data = s.ActionWriteSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        a = uc.UpdateActionUseCase().execute(a, actor=request.user, request=request, **data.validated_data)
        return self._out(request, a)

    @extend_schema(request=s.TrackSerializer, responses=s.ActionSerializer)
    @action(detail=True, methods=['post'])
    def track(self, request, pk=None):
        data = s.TrackSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        a = uc.TrackActionUseCase().execute(self._get(request, pk), actor=request.user, target=data.validated_data['status'])
        return self._out(request, a)

    @extend_schema(request=s.PostponeSerializer, responses=s.ActionSerializer)
    @action(detail=True, methods=['post'])
    def postpone(self, request, pk=None):
        data = s.PostponeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        a = uc.PostponeActionUseCase().execute(self._get(request, pk), actor=request.user, request=request, **data.validated_data)
        return self._out(request, a)

    @extend_schema(request=s.CloseSerializer, responses=s.ActionSerializer)
    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        data = s.CloseSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        a = uc.CloseActionUseCase().execute(self._get(request, pk), actor=request.user, evidence=v.get('evidence'), closed_on=v.get('closed_on') or uc.today(), request=request)
        return self._out(request, a)

    @extend_schema(request=s.CancelSerializer, responses=s.ActionSerializer)
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        data = s.CancelSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        a = uc.CancelActionUseCase().execute(self._get(request, pk), actor=request.user, reason=data.validated_data['reason'], request=request)
        return self._out(request, a)

    @extend_schema(request=s.DecideSerializer, responses=s.ActionSerializer)
    @action(detail=True, methods=['post'], url_path='decide-priority')
    def decide_priority(self, request, pk=None):
        data = s.DecideSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        a = uc.DecidePriorityUseCase().execute(self._get(request, pk), actor=request.user, request=request, **data.validated_data)
        return self._out(request, a)

    @extend_schema(responses=s.ActionSerializer(many=True))
    @action(detail=False, methods=['get'])
    def alerts(self, request):
        """Alertes P1 : actions P1 actives dans le périmètre de l'utilisateur (bandeau visible dès la saisie)."""
        qs = self._scoped().filter(priority='P1', status__in=rules.ACTIVE).order_by('created_at')
        return Response(s.ActionSerializer(qs, many=True, context=self.get_serializer_context()).data)

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ('mission_site', 'mission', 'as_of')])
    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Actions par état et par priorité, retards, budget (chaque action comptée une fois, quel que soit le nombre de constats liés)."""
        as_of = parse_date(request.query_params.get('as_of')) or uc.today()
        qs = self._scoped()
        p = request.query_params
        if p.get('mission_site'):
            qs = qs.filter(mission_site_id=p['mission_site'])
        if p.get('mission'):
            qs = qs.filter(mission_site__mission_id=p['mission'])
        by_status = {r['status']: r['n'] for r in qs.values('status').annotate(n=Count('id'))}
        active = qs.filter(status__in=rules.ACTIVE)
        by_priority = {r['priority']: r['n'] for r in active.values('priority').annotate(n=Count('id'))}
        late = active.filter(Q(agreed_due__lt=as_of) | Q(agreed_due__isnull=True, target_due__lt=as_of))
        budget = qs.exclude(status=ActionStatus.CANCELLED).aggregate(t=Sum('budget_fcfa'))['t']
        return Response({'as_of': as_of, 'total': qs.count(), 'by_status': by_status, 'active_by_priority': by_priority, 'overdue': late.count(),
                         'overdue_on_target_basis': late.filter(agreed_due__isnull=True).count(), 'p1_active': by_priority.get('P1', 0),
                         'budget_fcfa': budget, 'budget_missing': qs.exclude(status=ActionStatus.CANCELLED).filter(budget_fcfa__isnull=True).count()})
