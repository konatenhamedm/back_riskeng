from rest_framework import serializers

from apps.imports.infrastructure.models import ImportJob, ImportRowError, JobKind


class ImportRowErrorSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImportRowError
        fields = ['level', 'sheet', 'row', 'field', 'message']


class ImportJobSerializer(serializers.ModelSerializer):
    errors = serializers.SerializerMethodField()
    error_total = serializers.SerializerMethodField()
    kind_label = serializers.CharField(source='get_kind_display', read_only=True)

    class Meta:
        model = ImportJob
        fields = ['id', 'kind', 'kind_label', 'filename', 'sha256', 'status', 'stats', 'created_at', 'applied_at', 'errors', 'error_total']

    def get_errors(self, obj):
        if not self.context.get('with_errors'):
            return []
        return ImportRowErrorSerializer(obj.errors.all()[:500], many=True).data

    def get_error_total(self, obj) -> int:
        return obj.errors.count()


class UploadSerializer(serializers.Serializer):
    file = serializers.FileField()
    kind = serializers.ChoiceField(choices=JobKind.choices)


class ApplySerializer(serializers.Serializer):
    skip_errors = serializers.BooleanField(required=False, default=False)
