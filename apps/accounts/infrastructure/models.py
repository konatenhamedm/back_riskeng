from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models

from apps.common.roles import Role


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("L'adresse e-mail est obligatoire")
        user = self.model(email=self.normalize_email(email), **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault('is_staff', True)
        extra.setdefault('is_superuser', True)
        extra.setdefault('role', Role.ADMIN)
        return self.create_user(email, password, **extra)


class User(AbstractUser):
    """Compte individuel : membre du cabinet (admin, relecteur, ingénieur) ou profil RH / Employé d'une entreprise assurée."""

    username = None
    email = models.EmailField('Adresse e-mail', unique=True)
    phone = models.CharField('Téléphone', max_length=30, blank=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.ENGINEER)
    can_sign_technical_opinion = models.BooleanField('Habilité à signer un avis technique', default=False)
    signature_name = models.CharField(max_length=150, blank=True)
    mfa_enabled = models.BooleanField(default=False)
    mfa_secret = models.CharField(max_length=255, blank=True)
    # Incrémenté à la désactivation / changement de mot de passe : invalide les jetons déjà émis.
    session_epoch = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['first_name', 'last_name']

    class Meta:
        verbose_name = 'Utilisateur'
        verbose_name_plural = 'Utilisateurs'
        ordering = ['last_name', 'first_name']

    @property
    def full_name(self) -> str:
        return f'{self.first_name} {self.last_name}'.strip() or self.email

    def __str__(self):
        return f'{self.full_name} ({self.get_role_display()})'


class Invitation(models.Model):
    """Invitation à créer un compte (comptes sur invitation uniquement). Le jeton n'est stocké que haché."""

    email = models.EmailField()
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.ENGINEER)
    can_sign_technical_opinion = models.BooleanField(default=False)
    # Profils RH / Employé : entreprise assurée à laquelle le compte sera rattaché à l'acceptation.
    organization = models.ForeignKey('directory.Organization', null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    invited_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name='invitations_sent')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class AuditLog(models.Model):
    """Journal d'audit en ajout seul : aucune modification ni suppression applicative."""

    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    actor_email = models.CharField(max_length=254, blank=True)
    action = models.CharField(max_length=40, db_index=True)
    object_type = models.CharField(max_length=60, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['-occurred_at']
        indexes = [models.Index(fields=['object_type', 'object_id'])]

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("Le journal d'audit est en ajout seul.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Le journal d'audit est en ajout seul.")
