from rest_framework import serializers

from apps.accounts.infrastructure.models import AuditLog, Invitation, User
from apps.common.roles import Role


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    otp = serializers.CharField(write_only=True, required=False, allow_blank=True)


class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    mfa_setup_required = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'email', 'first_name', 'last_name', 'full_name', 'phone', 'role',
                  'can_sign_technical_opinion', 'signature_name', 'mfa_enabled', 'mfa_setup_required', 'is_active', 'last_login']
        read_only_fields = ['id', 'email', 'mfa_enabled', 'last_login']

    def get_mfa_setup_required(self, obj) -> bool:
        return obj.role == Role.ADMIN and not obj.mfa_enabled


class UserAdminCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False)
    role = serializers.ChoiceField(choices=Role.choices)

    class Meta:
        model = User
        fields = ['email', 'first_name', 'last_name', 'phone', 'role', 'can_sign_technical_opinion', 'password']


class InvitationSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()

    class Meta:
        model = Invitation
        fields = ['id', 'email', 'role', 'can_sign_technical_opinion', 'expires_at', 'accepted_at', 'created_at', 'status']
        read_only_fields = ['id', 'expires_at', 'accepted_at', 'created_at', 'status']

    def get_status(self, obj) -> str:
        from django.utils import timezone
        return 'accepted' if obj.accepted_at else 'expired' if obj.expires_at < timezone.now() else 'pending'


class AcceptInvitationSerializer(serializers.Serializer):
    token = serializers.CharField()
    password = serializers.CharField(write_only=True)
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    password = serializers.CharField(write_only=True)


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)


class OtpCodeSerializer(serializers.Serializer):
    code = serializers.CharField()


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = ['id', 'occurred_at', 'actor', 'actor_email', 'action', 'object_type', 'object_id', 'before', 'after', 'ip']
