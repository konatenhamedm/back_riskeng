from django.db import models
from django.db.models import Q

from apps.common.infrastructure.base import UUIDModel


class Organization(UUIDModel):
    """Organisation générique. Ses rôles (mandant, assureur…) sont attribués au niveau de la mission."""

    name = models.CharField(max_length=200)
    legal_form = models.CharField(max_length=80, blank=True)
    registration_no = models.CharField(max_length=80, blank=True)
    address = models.CharField(max_length=300, blank=True)
    country = models.CharField(max_length=80, blank=True, default="Côte d'Ivoire")
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Site(UUIDModel):
    """Établissement : identifiant permanent, adresse, activité, société exploitante. Les homonymes restent distincts."""

    permanent_code = models.CharField(max_length=20, unique=True, editable=False)
    name = models.CharField(max_length=200)  # volontairement non unique
    address = models.CharField(max_length=300, blank=True)
    city = models.CharField(max_length=120, blank=True)
    country = models.CharField(max_length=80, blank=True, default="Côte d'Ivoire")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    activity = models.CharField(max_length=200, blank=True)
    operating_company = models.ForeignKey(Organization, null=True, blank=True, on_delete=models.PROTECT, related_name='sites')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name', 'permanent_code']

    def __str__(self):
        return f'{self.name} ({self.permanent_code})'


class Contact(UUIDModel):
    organization = models.ForeignKey(Organization, null=True, blank=True, on_delete=models.CASCADE, related_name='contacts')
    site = models.ForeignKey(Site, null=True, blank=True, on_delete=models.CASCADE, related_name='contacts')
    name = models.CharField(max_length=150)
    function = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ['name']
        constraints = [models.CheckConstraint(condition=Q(organization__isnull=False) | Q(site__isnull=False), name='contact_has_owner')]
