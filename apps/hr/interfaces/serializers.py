from rest_framework import serializers

from apps.directory.infrastructure.models import Organization, Site
from apps.hr.infrastructure.models import Employee, HrAccess


class OrganizationBriefSerializer(serializers.ModelSerializer):
    employee_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Organization
        fields = ['id', 'name', 'employee_count']


class EmployeeSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    site_name = serializers.CharField(source='site.name', read_only=True, default=None)
    account = serializers.SerializerMethodField()
    organization = serializers.PrimaryKeyRelatedField(queryset=Organization.objects.all())
    site = serializers.PrimaryKeyRelatedField(queryset=Site.objects.all(), required=False, allow_null=True)

    class Meta:
        model = Employee
        fields = ['id', 'organization', 'organization_name', 'matricule', 'last_name', 'first_name', 'full_name', 'email', 'phone',
                  'job_title', 'department', 'site', 'site_name', 'hire_date', 'is_active', 'account']
        read_only_fields = ['id', 'is_active']
        extra_kwargs = {'email': {'required': False, 'allow_blank': True}}

    def get_account(self, obj) -> str:
        """none : pas de compte · invited : invitation en attente · active : compte créé."""
        if obj.user_id:
            return 'active' if obj.user.is_active else 'disabled'
        return 'invited' if obj.email and getattr(obj, 'pending_invite', False) else 'none'

    def validate(self, attrs):
        site, org = attrs.get('site'), attrs.get('organization') or getattr(self.instance, 'organization', None)
        if site and org and site.operating_company_id != org.id:
            raise serializers.ValidationError({'site': 'Cet établissement n’appartient pas à cette entreprise.'})
        if self.instance and 'organization' in attrs and attrs['organization'] != self.instance.organization:
            raise serializers.ValidationError({'organization': 'On ne peut pas changer l’entreprise d’un employé.'})
        return attrs


class HrAccessSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source='user.full_name', read_only=True)
    user_email = serializers.CharField(source='user.email', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    is_current = serializers.BooleanField(read_only=True)

    class Meta:
        model = HrAccess
        fields = ['id', 'user', 'user_name', 'user_email', 'organization', 'organization_name', 'starts_on', 'ends_on', 'is_current']


class GrantAccessSerializer(serializers.Serializer):
    email = serializers.EmailField()
    organization = serializers.PrimaryKeyRelatedField(queryset=Organization.objects.filter(is_active=True))


class InviteBatchSerializer(serializers.Serializer):
    organization = serializers.PrimaryKeyRelatedField(queryset=Organization.objects.all())
    employee_ids = serializers.ListField(child=serializers.UUIDField(), required=False)


class ImportSerializer(serializers.Serializer):
    organization = serializers.PrimaryKeyRelatedField(queryset=Organization.objects.all())
    file = serializers.FileField()
    create_accounts = serializers.BooleanField(required=False, default=False)
    skip_errors = serializers.BooleanField(required=False, default=False)
