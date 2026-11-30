import hashlib
import os
import tempfile

from django.core.files import File
from django.http import FileResponse
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.accounts.application import audit
from apps.common.permissions import RoleBasedPermission
from apps.common.roles import ADMIN_ROLES
from apps.ops.application import reversibility
from apps.ops.infrastructure.models import OpsExport


class ExportSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)

    class Meta:
        model = OpsExport
        fields = ['id', 'filename', 'size', 'sha256', 'counts', 'created_by_name', 'created_at']


@extend_schema(tags=['Exploitation'])
class ExportViewSet(viewsets.GenericViewSet):
    """Export de réversibilité : réservé à l'administrateur du cabinet, journalisé, archive téléchargeable avec empreinte."""

    queryset = OpsExport.objects.select_related('created_by')
    serializer_class = ExportSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = ADMIN_ROLES
    write_roles = ADMIN_ROLES
    throttle_scope = 'sensitive'

    def list(self, request):
        return Response(ExportSerializer(self.get_queryset()[:50], many=True).data)

    @extend_schema(request=None, responses=ExportSerializer)
    def create(self, request):
        fd, tmp = tempfile.mkstemp(suffix='.zip', prefix='rg-export-')
        os.close(fd)
        try:
            manifest = reversibility.build_export(tmp)
            h = hashlib.sha256()
            with open(tmp, 'rb') as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b''):
                    h.update(chunk)
            name = f"export-reversibilite-{manifest['generated_at'][:19].replace(':', '').replace('-', '')}.zip"
            export = OpsExport(filename=name, size=os.path.getsize(tmp), sha256=h.hexdigest(), counts=manifest['counts'], created_by=request.user)
            with open(tmp, 'rb') as fh:
                export.file.save(name, File(fh), save=False)
            export.save()
        finally:
            os.remove(tmp)
        audit.record(audit.Action.DOWNLOAD_SENSITIVE, actor=request.user, request=request, obj=export, after={'export': 'reversibility', 'records': manifest['total_records'], 'sha256': export.sha256})
        return Response(ExportSerializer(export).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        e = get_object_or_404(OpsExport, pk=pk)
        audit.record(audit.Action.DOWNLOAD_SENSITIVE, actor=request.user, request=request, obj=e, after={'export': 'reversibility', 'download': True})
        resp = FileResponse(e.file.open('rb'), content_type='application/zip')
        resp['Content-Disposition'] = f'attachment; filename="{e.filename}"'
        resp['X-Checksum-SHA256'] = e.sha256
        resp['Cache-Control'] = 'private, no-store'
        return resp
