from rest_framework import serializers

from apps.evidence.infrastructure.models import Evidence
from apps.inspections.infrastructure.models import Control, Zone
from apps.questionnaires.infrastructure.models import VerificationMode


class EvidenceSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source='author.full_name', read_only=True, default=None)
    controls = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    zone_name = serializers.CharField(source='zone.name', read_only=True, default=None)
    is_image = serializers.SerializerMethodField()

    class Meta:
        model = Evidence
        fields = ['id', 'mission_site', 'kind', 'caption', 'zone', 'zone_name', 'author', 'author_name', 'taken_at', 'is_restricted', 'mime',
                  'size', 'original_name', 'scan_status', 'controls', 'client_uuid', 'created_at', 'is_image']

    def get_is_image(self, obj) -> bool:
        return obj.mime.startswith('image/') and obj.mime != 'image/heic'


class EvidenceUploadSerializer(serializers.Serializer):
    mission_site = serializers.UUIDField()
    file = serializers.FileField()
    kind = serializers.ChoiceField(choices=VerificationMode.choices, default=VerificationMode.DIRECT_OBSERVATION)
    caption = serializers.CharField(required=False, allow_blank=True, max_length=300)
    zone = serializers.PrimaryKeyRelatedField(queryset=Zone.objects.all(), required=False, allow_null=True)
    is_restricted = serializers.BooleanField(required=False, default=False)
    controls = serializers.PrimaryKeyRelatedField(queryset=Control.objects.all(), many=True, required=False)
    client_uuid = serializers.UUIDField(required=False, allow_null=True)
    taken_at = serializers.DateTimeField(required=False, allow_null=True)


class EvidenceUpdateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=VerificationMode.choices, required=False)
    caption = serializers.CharField(required=False, allow_blank=True, max_length=300)
    zone = serializers.PrimaryKeyRelatedField(queryset=Zone.objects.all(), required=False, allow_null=True)
    is_restricted = serializers.BooleanField(required=False)
    controls = serializers.PrimaryKeyRelatedField(queryset=Control.objects.all(), many=True, required=False)
