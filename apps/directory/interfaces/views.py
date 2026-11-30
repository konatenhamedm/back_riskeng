from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets

from apps.common.permissions import RoleBasedPermission
from apps.common.roles import REVIEW_ROLES
from apps.directory.application.use_cases import CreateSiteUseCase
from apps.directory.infrastructure.models import Contact, Organization, Site

from .serializers import ContactSerializer, OrganizationSerializer, SiteSerializer


class DirectoryViewSet(viewsets.ModelViewSet):
    """Annuaire : réservé à l'administration et aux responsables (les ingénieurs voient leurs sites via leurs dossiers)."""

    permission_classes = [RoleBasedPermission]
    read_roles = REVIEW_ROLES
    write_roles = REVIEW_ROLES


@extend_schema(tags=['Annuaire'])
class OrganizationViewSet(DirectoryViewSet):
    serializer_class = OrganizationSerializer

    def get_queryset(self):
        qs = Organization.objects.annotate(site_count=Count('sites', distinct=True))
        q = self.request.query_params.get('q')
        return qs.filter(Q(name__icontains=q) | Q(registration_no__icontains=q)) if q else qs


@extend_schema(tags=['Annuaire'])
class SiteViewSet(DirectoryViewSet):
    serializer_class = SiteSerializer

    def get_queryset(self):
        qs = Site.objects.select_related('operating_company')
        p = self.request.query_params
        if p.get('q'):
            qs = qs.filter(Q(name__icontains=p['q']) | Q(permanent_code__icontains=p['q']) | Q(city__icontains=p['q'])
                           | Q(operating_company__name__icontains=p['q']))
        if p.get('operating_company'):
            qs = qs.filter(operating_company_id=p['operating_company'])
        return qs

    def perform_create(self, serializer):
        serializer.instance = CreateSiteUseCase().execute(**serializer.validated_data)


@extend_schema(tags=['Annuaire'])
class ContactViewSet(DirectoryViewSet):
    serializer_class = ContactSerializer

    def get_queryset(self):
        qs = Contact.objects.all()
        p = self.request.query_params
        if p.get('organization'):
            qs = qs.filter(organization_id=p['organization'])
        if p.get('site'):
            qs = qs.filter(site_id=p['site'])
        return qs
