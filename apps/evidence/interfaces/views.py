import io

from django.http import FileResponse, HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from PIL import Image, ImageOps
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from apps.accounts.application import audit
from apps.common.exceptions import DomainError
from apps.common.permissions import IsActiveStaff
from apps.evidence.application import use_cases as uc
from apps.evidence.infrastructure.models import Evidence
from apps.inspections.interfaces.views import scoped_site
from apps.missions.application import access

from . import serializers as s


@extend_schema(tags=['Preuves'])
class EvidenceViewSet(viewsets.ViewSet):
    permission_classes = [IsActiveStaff]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    throttle_scope = 'upload'

    def _get(self, request, pk) -> Evidence:
        ev = get_object_or_404(Evidence.objects.select_related('mission_site__mission', 'author', 'zone').prefetch_related('controls'), pk=pk)
        if not access.can_view_mission_site(request.user, ev.mission_site):  # R02 : pièce jointe comprise
            raise DomainError("Accès refusé : cette pièce ne fait pas partie de vos affectations.", 'out_of_scope', status_code=403)
        return ev

    @extend_schema(parameters=[OpenApiParameter('mission_site', str, required=True), OpenApiParameter('control', str)], responses=s.EvidenceSerializer(many=True))
    def list(self, request):
        ms = scoped_site(request)
        qs = Evidence.objects.filter(mission_site=ms).select_related('author', 'zone').prefetch_related('controls')
        if request.query_params.get('control'):
            qs = qs.filter(controls=request.query_params['control'])
        return Response(s.EvidenceSerializer(qs, many=True).data)

    @extend_schema(request={'multipart/form-data': s.EvidenceUploadSerializer}, responses=s.EvidenceSerializer)
    def create(self, request):
        data = s.EvidenceUploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = dict(data.validated_data)
        ms = scoped_site(request, str(v.pop('mission_site')))
        ev, created = uc.UploadEvidenceUseCase().execute(actor=request.user, ms=ms, upload=v.pop('file'), request=request, controls=v.pop('controls', []), **v)
        resp = Response(s.EvidenceSerializer(ev).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
        if not created:
            resp['X-Replayed'] = 'true'
        return resp

    @extend_schema(responses=s.EvidenceSerializer)
    def retrieve(self, request, pk=None):
        return Response(s.EvidenceSerializer(self._get(request, pk)).data)

    @extend_schema(request=s.EvidenceUpdateSerializer, responses=s.EvidenceSerializer)
    def partial_update(self, request, pk=None):
        ev = self._get(request, pk)
        data = s.EvidenceUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        ev = uc.UpdateEvidenceUseCase().execute(ev, actor=request.user, request=request, **data.validated_data)
        return Response(s.EvidenceSerializer(ev).data)

    def destroy(self, request, pk=None):
        uc.DeleteEvidenceUseCase().execute(self._get(request, pk), actor=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(responses={200: bytes})
    @action(detail=True, methods=['get'])
    def file(self, request, pk=None):
        ev = self._get(request, pk)
        if ev.is_restricted:
            audit.record(audit.Action.DOWNLOAD_SENSITIVE, actor=request.user, request=request, obj=ev)
        resp = FileResponse(ev.file.open('rb'), content_type=ev.mime)
        safe = ''.join(ch for ch in ev.original_name if ch.isalnum() or ch in '._- ') or 'piece'
        resp['Content-Disposition'] = f'inline; filename="{safe}"'
        resp['Cache-Control'] = 'private, max-age=0, no-store'
        return resp

    @extend_schema(responses={200: bytes})
    @action(detail=True, methods=['get'])
    def thumbnail(self, request, pk=None):
        ev = self._get(request, pk)
        if ev.mime not in ('image/jpeg', 'image/png', 'image/webp'):
            raise DomainError("Pas d'aperçu pour ce type de fichier.", 'no_thumbnail', status_code=404)
        with ev.file.open('rb') as fh:
            img = ImageOps.exif_transpose(Image.open(fh))
            img.thumbnail((360, 360))
            out = io.BytesIO()
            img.convert('RGB').save(out, 'JPEG', quality=78)
        resp = HttpResponse(out.getvalue(), content_type='image/jpeg')
        resp['Cache-Control'] = 'private, max-age=0, no-store'
        return resp
