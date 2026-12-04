"""Périmètre d'accès : quelles entreprises assurées un utilisateur peut-il voir ?"""
from apps.common.roles import Role
from apps.directory.infrastructure.models import Organization
from apps.hr.infrastructure.models import Employee, HrAccess


def organizations_of(user):
    """Admin : toutes les entreprises actives. RH : celles de ses accès en cours. Employé : la sienne. Autres : aucune."""
    if user.role == Role.ADMIN:
        return Organization.objects.filter(is_active=True)
    if user.role == Role.HR:
        return Organization.objects.filter(is_active=True, id__in=HrAccess.active().filter(user=user).values('organization_id'))
    if user.role == Role.EMPLOYEE:
        return Organization.objects.filter(id__in=Employee.objects.filter(user=user, is_active=True).values('organization_id'))
    return Organization.objects.none()


def can_manage_employees(user, organization_id) -> bool:
    return user.role in (Role.ADMIN, Role.HR) and organizations_of(user).filter(pk=organization_id).exists()


def employees_for(user):
    return Employee.objects.select_related('organization', 'site', 'user').filter(organization__in=organizations_of(user))
