from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.application import audit
from apps.accounts.application.use_cases import InviteUserUseCase
from apps.accounts.infrastructure.models import Invitation, User
from apps.common.exceptions import DomainError
from apps.common.permissions import RoleBasedPermission, roles_permission
from apps.common.roles import ADMIN_ROLES, HR_ROLES, Role
from apps.directory.infrastructure.models import Site
from apps.hr.application import excel, scope, services
from apps.hr.infrastructure.models import Employee, HrAccess

from . import serializers as s


def _check_org(user, organization):
    if not scope.can_manage_employees(user, organization.pk):
        raise PermissionDenied("Vous n'avez pas accès à cette entreprise.")


@extend_schema(tags=['RH'])
class OrganizationListViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Entreprises assurées accessibles à l'utilisateur (sélecteur d'entreprise du module RH)."""

    serializer_class = s.OrganizationBriefSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = HR_ROLES
    write_roles = HR_ROLES
    pagination_class = None

    def get_queryset(self):
        return scope.organizations_of(self.request.user).annotate(employee_count=Count('employees', filter=Q(employees__is_active=True), distinct=True)).order_by('name')

    @extend_schema(responses={200: list})
    @action(detail=True, methods=['get'])
    def sites(self, request, pk=None):
        """Établissements de l'entreprise (liste de choix de l'affectation) : le RH n'a pas accès à l'annuaire du cabinet."""
        org = self.get_object()
        return Response([{'id': str(x.id), 'name': x.name} for x in Site.objects.filter(operating_company=org, is_active=True).order_by('name')])


@extend_schema(tags=['RH'])
class EmployeeViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Employés des entreprises assurées. Réservé à l'administration et aux RH, dans leur périmètre d'entreprises."""

    serializer_class = s.EmployeeSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = HR_ROLES
    write_roles = HR_ROLES

    def get_queryset(self):
        qs = scope.employees_for(self.request.user).annotate(pending_invite=Exists(
            Invitation.objects.filter(email__iexact=OuterRef('email'), organization=OuterRef('organization'), accepted_at__isnull=True, expires_at__gt=timezone.now())))
        p = self.request.query_params
        if p.get('organization'):
            qs = qs.filter(organization_id=p['organization'])
        if p.get('q'):
            qs = qs.filter(Q(last_name__icontains=p['q']) | Q(first_name__icontains=p['q']) | Q(matricule__icontains=p['q']) | Q(email__icontains=p['q'])
                           | Q(job_title__icontains=p['q']) | Q(department__icontains=p['q']))
        if p.get('status') in ('active', 'inactive'):
            qs = qs.filter(is_active=p['status'] == 'active')
        if p.get('account') == 'yes':
            qs = qs.filter(user__isnull=False)
        elif p.get('account') == 'no':
            qs = qs.filter(user__isnull=True)
        return qs

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        _check_org(request.user, data.validated_data['organization'])
        emp = services.CreateEmployeeUseCase().execute(**data.validated_data, actor=request.user, request=request)
        return Response(self.get_serializer(emp).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        emp = self.get_object()
        data = self.get_serializer(emp, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        vals = {k: v for k, v in data.validated_data.items() if k != 'organization'}
        emp = services.UpdateEmployeeUseCase().execute(emp, actor=request.user, request=request, **vals)
        return Response(self.get_serializer(emp).data)

    @extend_schema(request=None, responses=s.EmployeeSerializer)
    @action(detail=True, methods=['post'])
    def deactivate(self, request, pk=None):
        emp = services.SetEmployeeActiveUseCase().execute(self.get_object(), active=False, actor=request.user, request=request)
        return Response(self.get_serializer(emp).data)

    @extend_schema(request=None, responses=s.EmployeeSerializer)
    @action(detail=True, methods=['post'])
    def reactivate(self, request, pk=None):
        emp = services.SetEmployeeActiveUseCase().execute(self.get_object(), active=True, actor=request.user, request=request)
        return Response(self.get_serializer(emp).data)

    @extend_schema(request=None, responses={200: dict})
    @action(detail=True, methods=['post'])
    def invite(self, request, pk=None):
        """Génère le compte de connexion de cet employé (invitation par e-mail)."""
        res = services.InviteEmployeesUseCase().execute([self.get_object()], actor=request.user, request=request)
        if res['skipped'] and not res['invited']:
            raise DomainError(res['skipped'][0]['reason'], 'cannot_invite', status_code=422)
        return Response(res)

    @extend_schema(request=s.InviteBatchSerializer, responses={200: dict})
    @action(detail=False, methods=['post'], url_path='invite-batch')
    def invite_batch(self, request):
        """Invite en lot : les employés listés, ou à défaut tous ceux de l'entreprise qui n'ont pas encore de compte."""
        data = s.InviteBatchSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        org = data.validated_data['organization']
        _check_org(request.user, org)
        qs = Employee.objects.filter(organization=org, is_active=True, user__isnull=True).exclude(email='')
        if data.validated_data.get('employee_ids'):
            qs = qs.filter(pk__in=data.validated_data['employee_ids'])
        return Response(services.InviteEmployeesUseCase().execute(list(qs), actor=request.user, request=request))

    @extend_schema(responses={200: bytes})
    @action(detail=False, methods=['get'])
    def template(self, request):
        """Modèle Excel à remplir. Avec `organization`, la colonne Établissement propose les établissements de l'entreprise."""
        names = []
        if request.query_params.get('organization'):
            org = scope.organizations_of(request.user).filter(pk=request.query_params['organization']).first()
            if not org:
                raise PermissionDenied("Vous n'avez pas accès à cette entreprise.")
            names = list(Site.objects.filter(operating_company=org, is_active=True).order_by('name').values_list('name', flat=True))
        resp = HttpResponse(excel.build_template(names), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        resp['Content-Disposition'] = f'attachment; filename="RISKENG_Modele_Employes_v{excel.TEMPLATE_VERSION}.xlsx"'
        return resp

    def _planned(self, request):
        data = s.ImportSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        org = data.validated_data['organization']
        _check_org(request.user, org)
        return data.validated_data, org, excel.plan(org, excel.read_rows(data.validated_data['file']))

    @extend_schema(request=s.ImportSerializer, responses={200: dict})
    @action(detail=False, methods=['post'], url_path='import/preview')
    def import_preview(self, request):
        """Contrôle le fichier sans rien écrire : lignes à créer / mettre à jour, erreurs localisées par ligne et colonne."""
        v, _, p = self._planned(request)
        return Response(excel.preview_payload(p, v['create_accounts']))

    @extend_schema(request=s.ImportSerializer, responses={200: dict})
    @action(detail=False, methods=['post'], url_path='import')
    def import_apply(self, request):
        """Applique l'import. `create_accounts` : envoie en même temps les invitations de création de compte."""
        v, org, p = self._planned(request)
        res = excel.apply(org, p, skip_errors=v['skip_errors'], actor=request.user, request=request)
        touched = res.pop('employees')
        accounts = None
        if v['create_accounts']:   # hors transaction d'import : un échec d'envoi ne défait pas l'import
            ids = [e.pk for e in touched]
            accounts = services.InviteEmployeesUseCase().execute(Employee.objects.filter(pk__in=ids).select_related('organization'), actor=request.user, request=request)
        return Response({**res, 'accounts': accounts})


@extend_schema(tags=['RH'])
class HrAccessViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Accès RH (administration uniquement) : qui gère quelles entreprises, interne ou cabinet RH externe."""

    serializer_class = s.HrAccessSerializer
    permission_classes = [RoleBasedPermission]
    read_roles = ADMIN_ROLES
    write_roles = ADMIN_ROLES

    def get_queryset(self):
        qs = HrAccess.objects.select_related('user', 'organization')
        p = self.request.query_params
        if p.get('organization'):
            qs = qs.filter(organization_id=p['organization'])
        if p.get('current') == '1':
            qs = qs.filter(pk__in=HrAccess.active().values('pk'))
        return qs

    @extend_schema(request=s.GrantAccessSerializer, responses={200: dict})
    @action(detail=False, methods=['post'])
    def grant(self, request):
        """Donne à une personne l'accès RH d'une entreprise : compte existant → accès immédiat ; sinon invitation par e-mail."""
        data = s.GrantAccessSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        email, org = User.objects.normalize_email(data.validated_data['email']), data.validated_data['organization']
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            inv = InviteUserUseCase().execute(email=email, role=Role.HR, organization=org, actor=request.user, request=request)
            return Response({'status': 'invited', 'email': inv.email}, status=status.HTTP_201_CREATED)
        if user.role != Role.HR:
            raise DomainError('Cette adresse appartient à un compte qui n’est pas un profil RH.', 'not_hr_account', status_code=409)
        acc, created = HrAccess.objects.get_or_create(user=user, organization=org, defaults={'granted_by': request.user})
        if not created and not acc.is_current:   # accès terminé puis redonné
            acc.starts_on, acc.ends_on, acc.granted_by = timezone.localdate(), None, request.user
            acc.save()
        elif not created:
            raise DomainError('Cette personne a déjà accès à cette entreprise.', 'already_granted', status_code=409)
        audit.record(audit.Action.HR_ACCESS_GRANT, actor=request.user, request=request, obj=acc, after={'user': user.email, 'organization': org.name})
        return Response({'status': 'granted', 'email': user.email}, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=s.HrAccessSerializer)
    @action(detail=True, methods=['post'])
    def end(self, request, pk=None):
        """Met fin à l'accès (changement de prestataire) : la personne ne voit plus l'entreprise, l'historique reste."""
        acc = self.get_object()
        acc.ends_on = timezone.localdate()
        acc.save(update_fields=['ends_on', 'updated_at'])
        audit.record(audit.Action.HR_ACCESS_REVOKE, actor=request.user, request=request, obj=acc, after={'user': acc.user.email, 'organization': acc.organization.name})
        return Response(self.get_serializer(acc).data)

    @extend_schema(responses={200: dict})
    @action(detail=False, methods=['get'])
    def invitations(self, request):
        """Invitations RH en attente de création de compte."""
        qs = Invitation.objects.filter(role=Role.HR, accepted_at__isnull=True, expires_at__gt=timezone.now()).select_related('organization')
        return Response([{'id': i.id, 'email': i.email, 'organization': str(i.organization_id), 'organization_name': i.organization.name, 'expires_at': i.expires_at} for i in qs])


@extend_schema(tags=['RH'], responses={200: s.EmployeeSerializer})
class MyEmployeeProfileView(APIView):
    """Espace de l'employé : sa propre fiche (lecture seule)."""

    permission_classes = [roles_permission(Role.EMPLOYEE)]

    def get(self, request):
        emp = Employee.objects.select_related('organization', 'site', 'user').filter(user=request.user).first()
        if not emp:
            raise DomainError('Aucune fiche employé liée à ce compte.', 'no_employee_profile', status_code=404)
        return Response(s.EmployeeSerializer(emp).data)
