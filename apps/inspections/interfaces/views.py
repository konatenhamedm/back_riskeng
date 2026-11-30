from django.db.models import Prefetch
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.common.application.idempotency import client_id, existing_for_client_id, run_idempotent
from apps.common.exceptions import ConflictError, DomainError
from apps.common.permissions import IsActiveStaff
from apps.inspections.application import use_cases as uc
from apps.inspections.domain import completeness as dom
from apps.inspections.infrastructure.models import Control, Measurement, Zone
from apps.missions.application import access
from apps.missions.infrastructure.models import MissionSite
from apps.questionnaires.infrastructure.models import Question

from . import serializers as s

SITE_PARAM = OpenApiParameter('mission_site', str, required=True)


def scoped_site(request, pk=None) -> MissionSite:
    """Dossier demandé, avec refus (403) hors affectation."""
    pk = pk or request.query_params.get('mission_site')
    if not pk:
        raise ValidationError({'mission_site': 'Paramètre obligatoire.'})
    try:
        ms = get_object_or_404(MissionSite.objects.select_related('mission'), pk=pk)
    except Exception:
        raise DomainError('Dossier introuvable.', 'not_found', status_code=404)
    if not access.can_view_mission_site(request.user, ms):
        raise DomainError("Accès refusé : ce dossier ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
    return ms


def control_qs():
    return (Control.objects.select_related('question__theme', 'question__module', 'zone', 'engineer')
            .prefetch_related('measurements', 'evidences', 'actions'))


@extend_schema(tags=['Saisie'])
class ControlViewSet(viewsets.ViewSet):
    permission_classes = [IsActiveStaff]

    def _get(self, request, pk) -> Control:
        c = get_object_or_404(control_qs(), pk=pk)
        if not access.can_view_mission_site(request.user, c.mission_site):
            raise DomainError("Accès refusé : ce dossier ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return c

    @extend_schema(parameters=[SITE_PARAM, OpenApiParameter('status', str), OpenApiParameter('theme', str), OpenApiParameter('q', str)], responses=s.ControlSerializer(many=True))
    def list(self, request):
        ms = scoped_site(request)
        qs = control_qs().filter(mission_site=ms)
        p = request.query_params
        if p.get('theme'):
            qs = qs.filter(question__theme_id=p['theme'])
        if p.get('q'):
            qs = qs.filter(question__label__icontains=p['q']) | qs.filter(question__code__icontains=p['q'])
        data = s.ControlSerializer(qs, many=True, context={'request': request}).data
        if p.get('status'):
            wanted = {x.upper() for x in p['status'].split(',')}
            data = [d for d in data if d['completeness']['status'] in wanted]
        return Response(data)

    @extend_schema(responses=s.ControlSerializer)
    def retrieve(self, request, pk=None):
        return Response(s.ControlSerializer(self._get(request, pk), context={'request': request}).data)

    @extend_schema(request=s.ControlUpdateSerializer, responses=s.ControlSerializer)
    def partial_update(self, request, pk=None):
        c = self._get(request, pk)
        data = s.ControlUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)

        def run():
            try:
                updated = uc.UpdateControlUseCase().execute(c.pk, version=v.pop('version'), actor=request.user, data=v, request=request)
            except ConflictError as e:
                fresh = control_qs().get(pk=c.pk)
                e.extra['current'] = s.ControlSerializer(fresh, context={'request': request}).data
                raise
            return Response(s.ControlSerializer(control_qs().get(pk=updated.pk), context={'request': request}).data)

        return run_idempotent(request, run)

    @extend_schema(request=None, responses=s.ControlSerializer)
    def create(self, request):
        ms = scoped_site(request, request.data.get('mission_site'))
        question = get_object_or_404(Question, pk=request.data.get('question'))
        zone = get_object_or_404(Zone, pk=request.data['zone']) if request.data.get('zone') else None

        def run():
            c = uc.CreateControlUseCase().execute(mission_site=ms, question=question, zone=zone, actor=request.user)
            return Response(s.ControlSerializer(control_qs().get(pk=c.pk), context={'request': request}).data, status=status.HTTP_201_CREATED)

        return run_idempotent(request, run)

    @extend_schema(request=s.MeasurementSerializer, responses=s.MeasurementSerializer)
    @action(detail=True, methods=['post'], url_path='measurements')
    def add_measurement(self, request, pk=None):
        c = self._get(request, pk)
        cid = client_id(request)            # création hors connexion : l'id est choisi par le client, la création est rejouable
        prior = existing_for_client_id(Measurement, cid, lambda o: o.control_id == c.pk)
        if prior:
            return Response(s.MeasurementSerializer(prior).data, status=status.HTTP_200_OK)
        data = s.MeasurementSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        m = uc.SaveMeasurementUseCase().execute(control=c, actor=request.user, **({'id': cid} if cid else {}), **data.validated_data)
        return Response(s.MeasurementSerializer(m).data, status=status.HTTP_201_CREATED)

    @extend_schema(parameters=[SITE_PARAM])
    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Documentés / applicables avec numérateur et dénominateur, global et par thème."""
        ms = scoped_site(request)
        rows = [(c.question.theme_id, c.question.theme.label, uc.evaluate_control(c).status) for c in control_qs().filter(mission_site=ms)]
        by_theme = {}
        for tid, label, st in rows:
            by_theme.setdefault((str(tid), label), []).append(st)
        return Response({'overall': dom.summarize([r[2] for r in rows]),
                         'themes': [{'theme': k[0], 'label': k[1], **dom.summarize(v)} for k, v in sorted(by_theme.items(), key=lambda kv: kv[0][1])]})

    @extend_schema(parameters=[SITE_PARAM])
    @action(detail=False, methods=['get'], url_path='submission-check')
    def submission_check(self, request):
        """Avant soumission : contrôles incomplets / anomalies avec lien vers la fiche (id du contrôle)."""
        ms = scoped_site(request)
        issues, statuses = [], []
        for c in control_qs().filter(mission_site=ms):
            comp = uc.evaluate_control(c)
            statuses.append(comp.status)
            if comp.status in (dom.INCOMPLETE, dom.NA_ANOMALY):
                issues.append({'control': str(c.pk), 'code': c.question.code, 'question': c.question.label, 'theme': c.question.theme.label,
                               'status': comp.status, 'missing': comp.as_dict()['missing']})
        pending = statuses.count(dom.PENDING)
        return Response({'ready': not issues and pending == 0, 'pending': pending, 'issues': issues, 'summary': dom.summarize(statuses)})


@extend_schema(tags=['Saisie'])
class MeasurementViewSet(viewsets.ViewSet):
    permission_classes = [IsActiveStaff]

    def _get(self, request, pk) -> Measurement:
        m = get_object_or_404(Measurement.objects.select_related('control__mission_site__mission'), pk=pk)
        if not access.can_view_mission_site(request.user, m.control.mission_site):
            raise DomainError("Accès refusé : ce dossier ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return m

    @extend_schema(request=s.MeasurementSerializer, responses=s.MeasurementSerializer)
    def partial_update(self, request, pk=None):
        m = self._get(request, pk)
        data = s.MeasurementSerializer(m, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        m = uc.SaveMeasurementUseCase().execute(control=m.control, actor=request.user, instance=m, **data.validated_data)
        return Response(s.MeasurementSerializer(m).data)

    def destroy(self, request, pk=None):
        m = self._get(request, pk)
        uc.assert_can_edit(request.user, m.control.mission_site)
        m.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=['Saisie'])
class ZoneViewSet(viewsets.ViewSet):
    permission_classes = [IsActiveStaff]

    @extend_schema(parameters=[SITE_PARAM], responses=s.ZoneSerializer(many=True))
    def list(self, request):
        ms = scoped_site(request)
        return Response(s.ZoneSerializer(Zone.objects.filter(mission_site=ms), many=True).data)

    @extend_schema(request=s.ZoneSerializer, responses=s.ZoneSerializer)
    def create(self, request):
        ms = scoped_site(request, request.data.get('mission_site'))
        cid = client_id(request)
        prior = existing_for_client_id(Zone, cid, lambda o: o.mission_site_id == ms.pk)
        if prior:
            return Response(s.ZoneSerializer(prior).data, status=status.HTTP_200_OK)
        data = s.ZoneSerializer(data={'mission_site': ms.pk, 'name': request.data.get('name', ''), 'kind': request.data.get('kind', 'ZONE')})
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)
        v.pop('mission_site')
        zone = uc.SaveZoneUseCase().execute(mission_site=ms, actor=request.user, **({'id': cid} if cid else {}), **v)
        return Response(s.ZoneSerializer(zone).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=['Saisie'])
class AcceptedLimitViewSet(viewsets.ViewSet):
    """Limites acceptées : consignées par le relecteur avant validation ; elles figurent dans le rapport sans rien valider à sa place."""

    permission_classes = [IsActiveStaff]

    @extend_schema(parameters=[SITE_PARAM], responses=s.AcceptedLimitSerializer(many=True))
    def list(self, request):
        from apps.inspections.infrastructure.models import AcceptedLimit
        ms = scoped_site(request)
        return Response(s.AcceptedLimitSerializer(AcceptedLimit.objects.filter(mission_site=ms).select_related('accepted_by'), many=True).data)

    @extend_schema(request=s.AcceptedLimitSerializer, responses=s.AcceptedLimitSerializer)
    def create(self, request):
        from apps.inspections.infrastructure.models import AcceptedLimit
        ms = scoped_site(request, request.data.get('mission_site'))
        access.assert_site_manager(request.user, ms)
        access.assert_can_contribute(request.user, ms)
        data = s.AcceptedLimitSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not data.validated_data['reason'].strip():
            raise ValidationError({'reason': 'Le motif est obligatoire.'})
        obj = AcceptedLimit.objects.create(mission_site=ms, accepted_by=request.user, **data.validated_data)
        return Response(s.AcceptedLimitSerializer(obj).data, status=status.HTTP_201_CREATED)

    def destroy(self, request, pk=None):
        from apps.inspections.infrastructure.models import AcceptedLimit
        obj = get_object_or_404(AcceptedLimit.objects.select_related('mission_site__mission'), pk=pk)
        if not access.can_view_mission_site(request.user, obj.mission_site):
            raise DomainError("Accès refusé.", 'out_of_scope', status_code=403)
        access.assert_site_manager(request.user, obj.mission_site)
        access.assert_can_contribute(request.user, obj.mission_site)
        obj.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
