from rest_framework import serializers

from apps.directory.infrastructure.models import Contact, Organization, Site


class OrganizationSerializer(serializers.ModelSerializer):
    site_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Organization
        fields = ['id', 'name', 'legal_form', 'registration_no', 'address', 'country', 'notes', 'is_active', 'site_count']


class SiteSerializer(serializers.ModelSerializer):
    operating_company_name = serializers.CharField(source='operating_company.name', read_only=True, default=None)

    class Meta:
        model = Site
        fields = ['id', 'permanent_code', 'name', 'address', 'city', 'country', 'latitude', 'longitude', 'activity',
                  'operating_company', 'operating_company_name', 'is_active']
        read_only_fields = ['id', 'permanent_code']


class SiteBriefSerializer(serializers.ModelSerializer):
    """Vue réduite d'un site embarquée dans les dossiers (visible par l'ingénieur affecté)."""

    operating_company_name = serializers.CharField(source='operating_company.name', read_only=True, default=None)

    class Meta:
        model = Site
        fields = ['id', 'permanent_code', 'name', 'address', 'city', 'activity', 'operating_company_name']


class ContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contact
        fields = ['id', 'organization', 'site', 'name', 'function', 'email', 'phone']

    def validate(self, attrs):
        org = attrs.get('organization', getattr(self.instance, 'organization', None))
        site = attrs.get('site', getattr(self.instance, 'site', None))
        if not org and not site:
            raise serializers.ValidationError('Un contact doit être rattaché à une organisation ou à un site.')
        return attrs
