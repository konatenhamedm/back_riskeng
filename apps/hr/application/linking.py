"""Rattachement d'un compte nouvellement créé (par invitation) à l'entreprise assurée."""
from apps.accounts.application import audit
from apps.common.roles import Role
from apps.hr.infrastructure.models import Employee, HrAccess


def link_new_user(user, organization, *, invited_by=None):
    if user.role == Role.HR:
        HrAccess.objects.get_or_create(user=user, organization=organization, defaults={'granted_by': invited_by})
    elif user.role == Role.EMPLOYEE:
        emp = Employee.objects.filter(organization=organization, email__iexact=user.email, user__isnull=True, is_active=True).first()
        if emp:
            emp.user = user
            emp.save(update_fields=['user', 'updated_at'])
            # Le compte reprend l'identité de la fiche RH (source de vérité), quoi que la personne ait saisi à l'inscription.
            user.first_name, user.last_name, user.phone = emp.first_name, emp.last_name, emp.phone or user.phone
            user.save(update_fields=['first_name', 'last_name', 'phone', 'updated_at'])
            audit.record(audit.Action.INVITE_ACCEPT, actor=user, obj=emp, after={'employee': emp.matricule})
