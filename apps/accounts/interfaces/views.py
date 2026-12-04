from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.application import use_cases as uc
from apps.accounts.infrastructure.models import AuditLog, Invitation, User
from apps.common.permissions import IsActiveUser, RoleBasedPermission
from apps.common.roles import ADMIN_ROLES, REVIEW_ROLES, Role

from . import serializers as s


class PublicView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []


@extend_schema(tags=['Auth'], request=s.LoginSerializer)
class LoginView(PublicView):
    throttle_scope = 'login'

    def post(self, request):
        data = s.LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user, refresh = uc.LoginUseCase().execute(**data.validated_data, request=request)
        return Response({'access': str(refresh.access_token), 'refresh': str(refresh), 'user': s.UserSerializer(user).data})


@extend_schema(tags=['Auth'], responses=s.UserSerializer)
class MeView(generics.RetrieveAPIView):
    permission_classes = [IsActiveUser]
    serializer_class = s.UserSerializer

    def get_object(self):
        return self.request.user


@extend_schema(tags=['Auth'], request=s.AcceptInvitationSerializer, responses=s.UserSerializer)
class AcceptInvitationView(PublicView):
    throttle_scope = 'password_reset'

    def post(self, request):
        data = s.AcceptInvitationSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = uc.AcceptInvitationUseCase().execute(**data.validated_data, request=request)
        return Response(s.UserSerializer(user).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=['Auth'], request=s.PasswordResetRequestSerializer, responses={204: None})
class PasswordResetRequestView(PublicView):
    throttle_scope = 'password_reset'

    def post(self, request):
        data = s.PasswordResetRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        uc.RequestPasswordResetUseCase().execute(email=data.validated_data['email'])
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=['Auth'], request=s.PasswordResetConfirmSerializer, responses={204: None})
class PasswordResetConfirmView(PublicView):
    throttle_scope = 'password_reset'

    def post(self, request):
        data = s.PasswordResetConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        uc.ConfirmPasswordResetUseCase().execute(**data.validated_data, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=['Auth'], request=s.ChangePasswordSerializer)
class ChangePasswordView(APIView):
    permission_classes = [IsActiveUser]

    def post(self, request):
        data = s.ChangePasswordSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        refresh = uc.ChangePasswordUseCase().execute(request.user, **data.validated_data, request=request)
        return Response({'access': str(refresh.access_token), 'refresh': str(refresh)})


@extend_schema(tags=['Auth'])
class MfaSetupView(APIView):
    permission_classes = [IsActiveUser]

    def post(self, request):
        return Response(uc.SetupMfaUseCase().execute(request.user))


@extend_schema(tags=['Auth'], request=s.OtpCodeSerializer, responses=s.UserSerializer)
class MfaEnableView(APIView):
    permission_classes = [IsActiveUser]

    def post(self, request):
        data = s.OtpCodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        uc.EnableMfaUseCase().execute(request.user, code=data.validated_data['code'], request=request)
        request.user.refresh_from_db()
        return Response(s.UserSerializer(request.user).data)


@extend_schema(tags=['Utilisateurs'])
class UserViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                  mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Comptes : lecture admin/relecteur (affectations), écriture admin uniquement."""

    queryset = User.objects.exclude(role__in=(Role.HR, Role.EMPLOYEE))   # profils RH / Employé : gérés dans le module RH
    permission_classes = [RoleBasedPermission]
    read_roles = REVIEW_ROLES
    write_roles = ADMIN_ROLES

    def get_serializer_class(self):
        return s.UserAdminCreateSerializer if self.action == 'create' else s.UserSerializer

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = uc.CreateUserUseCase().execute(**data.validated_data, actor=request.user, request=request)
        return Response(s.UserSerializer(user).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        user = self.get_object()
        data = s.UserSerializer(user, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        user = uc.UpdateUserUseCase().execute(user, actor=request.user, request=request, **data.validated_data)
        return Response(s.UserSerializer(user).data)

    @extend_schema(request=None, responses=s.UserSerializer)
    @action(detail=True, methods=['post'])
    def deactivate(self, request, pk=None):
        user = uc.DeactivateUserUseCase().execute(self.get_object(), actor=request.user, request=request)
        return Response(s.UserSerializer(user).data)

    @extend_schema(request=None, responses=s.UserSerializer)
    @action(detail=True, methods=['post'], url_path='reset-mfa')
    def reset_mfa(self, request, pk=None):
        target = self.get_object()
        uc.DisableMfaUseCase().execute(request.user, target=target, request=request)
        return Response(s.UserSerializer(target).data)


@extend_schema(tags=['Utilisateurs'])
class InvitationViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    queryset = Invitation.objects.filter(organization__isnull=True)
    serializer_class = s.InvitationSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = ADMIN_ROLES
    write_roles = ADMIN_ROLES

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        inv = uc.InviteUserUseCase().execute(**data.validated_data, actor=request.user, request=request)
        body = self.get_serializer(inv).data
        if settings.DEBUG:  # facilite le développement sans serveur de mail
            body['dev_link'] = f'{settings.FRONTEND_URL}/accept-invite?token={inv.raw_token}'
        return Response(body, status=status.HTTP_201_CREATED)


@extend_schema(tags=['Audit'])
class AuditLogViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = s.AuditLogSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = ADMIN_ROLES
    write_roles = ADMIN_ROLES

    def get_queryset(self):
        qs = AuditLog.objects.all()
        p = self.request.query_params
        for field in ('action', 'object_type', 'object_id'):
            if p.get(field):
                qs = qs.filter(**{field: p[field]})
        if p.get('actor'):
            qs = qs.filter(actor_id=p['actor'])
        return qs
