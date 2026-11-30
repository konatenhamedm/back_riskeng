from django.http import HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status, viewsets
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.decorators import action

from apps.common.permissions import IsActiveStaff
from apps.common.roles import Role
from apps.portal.application import service
from apps.portal.infrastructure.models import ShareLink
from apps.reporting.infrastructure.models import Report


class ShareSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    report_title = serializers.CharField(source='report.title', read_only=True)

    class Meta:
        model = ShareLink
        fields = ['id', 'report', 'report_title', 'recipient_email', 'recipient_name', 'formats', 'encrypt_pdf', 'expires_at', 'max_downloads',
                  'downloads', 'failed_attempts', 'last_access_at', 'revoked_at', 'note', 'created_at', 'status']

    def get_status(self, o):
        from django.utils import timezone
        return 'revoked' if o.revoked_at else 'locked' if o.locked_at else 'expired' if o.expires_at <= timezone.now() else 'active'


class CreateShareSerializer(serializers.Serializer):
    report = serializers.UUIDField()
    recipient_email = serializers.EmailField()
    recipient_name = serializers.CharField(required=False, allow_blank=True, default='')
    days = serializers.IntegerField(required=False, default=14, min_value=1, max_value=90)
    formats = serializers.ListField(child=serializers.ChoiceField(choices=['PDF', 'DOCX']), required=False, default=['PDF'])
    max_downloads = serializers.IntegerField(required=False, default=10, min_value=1, max_value=100)
    encrypt_pdf = serializers.BooleanField(required=False, default=True)
    note = serializers.CharField(required=False, allow_blank=True, default='')


@extend_schema(tags=['Portail client'])
class ShareViewSet(viewsets.GenericViewSet):
    """Gestion des partages par le responsable de la mission (l'administrateur peut les consulter)."""
    permission_classes = [IsActiveStaff]
    serializer_class = ShareSerializer

    def _qs(self, request):
        q = ShareLink.objects.select_related('report')
        u = request.user
        if u.role == Role.ADMIN:
            return q
        return q.filter(report__mission__manager=u) if u.role == Role.REVIEWER else q.none()

    @extend_schema(responses=ShareSerializer(many=True))
    def list(self, request):
        q = self._qs(request)
        if request.query_params.get('report'):
            q = q.filter(report=request.query_params['report'])
        page = self.paginate_queryset(q)
        return self.get_paginated_response(ShareSerializer(page, many=True).data)

    @extend_schema(request=CreateShareSerializer, responses={201: dict})
    def create(self, request):
        d = CreateShareSerializer(data=request.data)
        d.is_valid(raise_exception=True)
        v = d.validated_data
        report = get_object_or_404(Report.objects.select_related('mission', 'mission_site__site'), pk=v['report'])
        share, token, code = service.create_share(report, actor=request.user, request=request, email=v['recipient_email'], name=v['recipient_name'], days=v['days'],
                                                  formats=v['formats'], max_downloads=v['max_downloads'], encrypt_pdf=v['encrypt_pdf'], note=v['note'])
        # jeton et code ne sont montrés qu'une fois : le code se transmet par un autre canal que le lien
        return Response({**ShareSerializer(share).data, 'url': service.portal_url(token), 'access_code': code}, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=ShareSerializer)
    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        share = get_object_or_404(self._qs(request), pk=pk)
        service.revoke(share, actor=request.user, request=request)
        return Response(ShareSerializer(share).data)

    @extend_schema(request=None, responses={200: dict})
    @action(detail=True, methods=['post'], url_path='reset-code')
    def reset_code(self, request, pk=None):
        share = get_object_or_404(self._qs(request), pk=pk)
        return Response({'access_code': service.regenerate_code(share, actor=request.user, request=request)})


class PortalCredentials(serializers.Serializer):
    token = serializers.CharField(max_length=200)
    code = serializers.CharField(max_length=40)
    fmt = serializers.CharField(required=False, default='PDF')


class _Public(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_scope = 'portal'


@extend_schema(tags=['Portail client'], request=PortalCredentials, responses={200: dict})
class PortalOpenView(_Public):
    def post(self, request):
        d = PortalCredentials(data=request.data)
        d.is_valid(raise_exception=True)
        return Response(service.open_share(d.validated_data['token'], d.validated_data['code'], request))


@extend_schema(tags=['Portail client'], request=PortalCredentials, responses={200: bytes})
class PortalDownloadView(_Public):
    def post(self, request):
        d = PortalCredentials(data=request.data)
        d.is_valid(raise_exception=True)
        data, mime, name = service.download(d.validated_data['token'], d.validated_data['code'], d.validated_data['fmt'], request)
        resp = HttpResponse(data, content_type=mime)
        resp['Content-Disposition'] = f'attachment; filename="{name}"'
        resp['Cache-Control'] = 'private, no-store'
        return resp
