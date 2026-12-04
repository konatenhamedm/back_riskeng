from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.common.infrastructure.base import UUIDModel


class Employee(UUIDModel):
    """Employé d'une entreprise assurée. La fiche existe indépendamment du compte de connexion (`user`, facultatif)."""

    organization = models.ForeignKey('directory.Organization', on_delete=models.PROTECT, related_name='employees')
    site = models.ForeignKey('directory.Site', null=True, blank=True, on_delete=models.SET_NULL, related_name='employees')
    matricule = models.CharField('Matricule', max_length=40)
    last_name = models.CharField('Nom', max_length=120)
    first_name = models.CharField('Prénoms', max_length=120)
    email = models.EmailField('Adresse e-mail', blank=True)
    phone = models.CharField('Téléphone', max_length=30, blank=True)
    job_title = models.CharField('Fonction', max_length=120, blank=True)
    department = models.CharField('Service', max_length=120, blank=True)
    hire_date = models.DateField("Date d'embauche", null=True, blank=True)
    is_active = models.BooleanField('En poste', default=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='employee_profile')

    class Meta:
        ordering = ['last_name', 'first_name']
        constraints = [models.UniqueConstraint(fields=['organization', 'matricule'], name='uniq_employee_matricule_per_org')]
        indexes = [models.Index(fields=['organization', 'is_active'])]

    @property
    def full_name(self) -> str:
        return f'{self.first_name} {self.last_name}'.strip()

    def __str__(self):
        return f'{self.matricule} — {self.full_name}'


class HrAccess(UUIDModel):
    """Rattachement d'un compte RH à une entreprise assurée. Un cabinet RH externe en a plusieurs ; un RH interne un seul.
    `ends_on` met fin à l'accès (changement de prestataire) sans perdre l'historique."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='hr_accesses')
    organization = models.ForeignKey('directory.Organization', on_delete=models.CASCADE, related_name='hr_accesses')
    starts_on = models.DateField(default=timezone.localdate)
    ends_on = models.DateField('Fin d’accès (exclue)', null=True, blank=True)   # l'accès cesse à cette date : ends_on = aujourd'hui = fin immédiate
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['organization__name']
        constraints = [models.UniqueConstraint(fields=['user', 'organization'], name='uniq_hr_access')]

    @classmethod
    def active(cls):
        today = timezone.localdate()
        return cls.objects.filter(starts_on__lte=today).filter(Q(ends_on__isnull=True) | Q(ends_on__gt=today))

    @property
    def is_current(self) -> bool:
        today = timezone.localdate()
        return self.starts_on <= today and (self.ends_on is None or self.ends_on > today)
