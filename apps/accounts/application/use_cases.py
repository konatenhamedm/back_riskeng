import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.application import audit
from apps.accounts.domain.lockout import is_locked
from apps.accounts.infrastructure import mfa
from apps.accounts.infrastructure.models import Invitation, User
from apps.common.exceptions import DomainError
from apps.common.roles import Role

INVITATION_DAYS = 7


def _key(email: str) -> str:
    return f'login-fail:{email.strip().lower()}'


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _check_password(password: str, user=None):
    try:
        validate_password(password, user)
    except DjangoValidationError as e:
        raise DomainError(' '.join(e.messages), 'weak_password', status_code=400)


def issue_tokens(user: User) -> RefreshToken:
    refresh = RefreshToken.for_user(user)
    refresh['epoch'] = user.session_epoch
    return refresh


def _fail(email, request):
    key = _key(email)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, settings.LOGIN_LOCKOUT_SECONDS)
    audit.record(audit.Action.LOGIN_FAILED, request=request, actor_email=email)


class LoginUseCase:
    """Authentifie (mot de passe + TOTP si activé), limite les tentatives, émet des jetons liés à `session_epoch`."""

    def execute(self, *, email: str, password: str, otp: str = '', request=None) -> tuple[User, RefreshToken]:
        key = _key(email)
        if is_locked(cache.get(key, 0), settings.LOGIN_MAX_FAILURES):
            raise DomainError('Trop de tentatives. Réessayez plus tard.', 'locked_out', status_code=429)
        user = authenticate(username=email, password=password)
        if user is None or not user.is_active:
            _fail(email, request)
            raise DomainError('Identifiants invalides.', 'invalid_credentials', status_code=401)
        if user.mfa_enabled:
            if not otp:
                raise DomainError('Code de vérification requis.', 'otp_required', status_code=401)
            if not mfa.verify(mfa.decrypt(user.mfa_secret), otp):
                _fail(email, request)
                raise DomainError('Code de vérification invalide.', 'invalid_otp', status_code=401)
        cache.delete(key)
        audit.record(audit.Action.LOGIN, actor=user, request=request)
        return user, issue_tokens(user)


class CreateUserUseCase:
    @transaction.atomic
    def execute(self, *, email, first_name, last_name, role, password=None, actor=None, request=None, **extra) -> User:
        if password:
            _check_password(password)
        user = User.objects.create_user(email=email, password=password, first_name=first_name,
                                        last_name=last_name, role=role, **extra)
        audit.record(audit.Action.USER_CREATE, actor=actor, request=request, obj=user, after={'email': user.email, 'role': role})
        return user


class UpdateUserUseCase:
    @transaction.atomic
    def execute(self, user: User, *, actor, request=None, **fields) -> User:
        before = {k: getattr(user, k) for k in fields}
        if 'is_active' in fields and not fields['is_active'] and user.pk == actor.pk:
            raise DomainError('Vous ne pouvez pas désactiver votre propre compte.', 'self_deactivation')
        if 'role' in fields and fields['role'] != user.role and user.pk == actor.pk:
            raise DomainError('Vous ne pouvez pas modifier votre propre rôle.', 'self_role_change')
        for k, v in fields.items():
            setattr(user, k, v)
        if fields.get('is_active') is False or ('role' in fields and before['role'] != fields['role']):
            user.session_epoch += 1  # droits modifiés / compte désactivé : sessions révoquées
        user.save()
        if 'role' in fields and before['role'] != fields['role']:
            audit.record(audit.Action.ROLE_CHANGE, actor=actor, request=request, obj=user, before={'role': before['role']}, after={'role': user.role})
        if fields.get('is_active') is False:
            audit.record(audit.Action.USER_DEACTIVATE, actor=actor, request=request, obj=user)
        return user


class DeactivateUserUseCase:
    def execute(self, user: User, *, actor, request=None) -> User:
        return UpdateUserUseCase().execute(user, actor=actor, request=request, is_active=False)


class InviteUserUseCase:
    @transaction.atomic
    def execute(self, *, email, role, can_sign_technical_opinion=False, organization=None, actor, request=None, send=True) -> Invitation:
        email = User.objects.normalize_email(email)
        if role in (Role.HR, Role.EMPLOYEE) and organization is None:
            raise DomainError('Une entreprise est obligatoire pour un profil RH ou Employé.', 'organization_required', status_code=400)
        if role not in (Role.HR, Role.EMPLOYEE):
            organization = None
        if User.objects.filter(email__iexact=email).exists():
            raise DomainError('Un compte existe déjà pour cette adresse.', 'email_taken', status_code=409)
        Invitation.objects.filter(email__iexact=email, accepted_at__isnull=True).delete()
        token = secrets.token_urlsafe(32)
        inv = Invitation.objects.create(
            email=email, role=role, can_sign_technical_opinion=can_sign_technical_opinion, token_hash=_hash(token),
            expires_at=timezone.now() + timedelta(days=INVITATION_DAYS), invited_by=actor, organization=organization,
        )
        link = f'{settings.FRONTEND_URL}/accept-invite?token={token}'
        where = f' pour {organization.name}' if organization else ''
        if send:
            send_mail("Invitation à rejoindre RISKENG", f"Vous êtes invité(e) à créer votre compte RISKENG{where}.\n\nLien (valable {INVITATION_DAYS} jours) : {link}\n",
                      settings.DEFAULT_FROM_EMAIL, [email])
        audit.record(audit.Action.USER_INVITE, actor=actor, request=request, obj=inv,
                     after={'email': email, 'role': role, **({'organization': organization.name} if organization else {})})
        inv.raw_token = token  # exposé uniquement pour les tests / le mode DEBUG
        return inv


class AcceptInvitationUseCase:
    @transaction.atomic
    def execute(self, *, token, password, first_name, last_name, request=None) -> User:
        inv = Invitation.objects.select_for_update().filter(token_hash=_hash(token)).first()
        if not inv or inv.accepted_at or inv.expires_at < timezone.now():
            raise DomainError('Invitation invalide ou expirée.', 'invalid_invitation', status_code=400)
        _check_password(password)
        user = User.objects.create_user(email=inv.email, password=password, first_name=first_name, last_name=last_name,
                                        role=inv.role, can_sign_technical_opinion=inv.can_sign_technical_opinion)
        inv.accepted_at = timezone.now()
        inv.save(update_fields=['accepted_at'])
        if inv.organization_id:   # profils RH / Employé : rattachement à l'entreprise assurée
            from apps.hr.application.linking import link_new_user
            link_new_user(user, inv.organization, invited_by=inv.invited_by)
        audit.record(audit.Action.INVITE_ACCEPT, actor=user, request=request, obj=user)
        return user


class RequestPasswordResetUseCase:
    """Réponse identique que le compte existe ou non (pas d'énumération)."""

    def execute(self, *, email: str):
        user = User.objects.filter(email__iexact=email.strip(), is_active=True).first()
        if not user:
            return
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        link = f'{settings.FRONTEND_URL}/reset-password?uid={uid}&token={default_token_generator.make_token(user)}'
        send_mail("Réinitialisation de votre mot de passe RISKENG", f'Lien valable 1 heure : {link}\n', settings.DEFAULT_FROM_EMAIL, [user.email])


class ConfirmPasswordResetUseCase:
    @transaction.atomic
    def execute(self, *, uid, token, password, request=None):
        try:
            user = User.objects.get(pk=force_str(urlsafe_base64_decode(uid)), is_active=True)
        except (User.DoesNotExist, ValueError, TypeError, OverflowError):
            user = None
        if not user or not default_token_generator.check_token(user, token):
            raise DomainError('Lien invalide ou expiré.', 'invalid_reset_link', status_code=400)
        _check_password(password, user)
        user.set_password(password)
        user.session_epoch += 1
        user.save(update_fields=['password', 'session_epoch', 'updated_at'])
        audit.record(audit.Action.PASSWORD_RESET, actor=user, request=request, obj=user)


class ChangePasswordUseCase:
    @transaction.atomic
    def execute(self, user: User, *, old_password, new_password, request=None) -> RefreshToken:
        if not user.check_password(old_password):
            raise DomainError('Mot de passe actuel incorrect.', 'wrong_password', status_code=400)
        _check_password(new_password, user)
        user.set_password(new_password)
        user.session_epoch += 1  # les autres sessions sont révoquées
        user.save(update_fields=['password', 'session_epoch', 'updated_at'])
        audit.record(audit.Action.PASSWORD_CHANGE, actor=user, request=request, obj=user)
        return issue_tokens(user)


class SetupMfaUseCase:
    def execute(self, user: User) -> dict:
        if user.mfa_enabled:
            raise DomainError('La double authentification est déjà activée.', 'mfa_already_enabled', status_code=409)
        secret = mfa.new_secret()
        user.mfa_secret = mfa.encrypt(secret)
        user.save(update_fields=['mfa_secret', 'updated_at'])
        return {'secret': secret, 'otpauth_uri': mfa.provisioning_uri(secret, user.email)}


class EnableMfaUseCase:
    def execute(self, user: User, *, code: str, request=None):
        if not user.mfa_secret or not mfa.verify(mfa.decrypt(user.mfa_secret), code):
            raise DomainError('Code invalide.', 'invalid_otp', status_code=400)
        user.mfa_enabled = True
        user.save(update_fields=['mfa_enabled', 'updated_at'])
        audit.record(audit.Action.MFA_ENABLE, actor=user, request=request, obj=user)


class DisableMfaUseCase:
    def execute(self, user: User, *, target: User, request=None):
        if target.role == Role.ADMIN and target.pk == user.pk:
            raise DomainError('Le second facteur est obligatoire pour les administrateurs.', 'mfa_required_for_admin', status_code=400)
        target.mfa_enabled = False
        target.mfa_secret = ''
        target.save(update_fields=['mfa_enabled', 'mfa_secret', 'updated_at'])
        audit.record(audit.Action.MFA_DISABLE, actor=user, request=request, obj=target)
