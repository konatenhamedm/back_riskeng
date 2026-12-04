"""Règles de gestion des employés (création, modification, départ) et génération des comptes."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction

from apps.accounts.application import audit
from apps.accounts.application.use_cases import InviteUserUseCase
from apps.accounts.infrastructure.models import User
from apps.common.exceptions import DomainError
from apps.common.roles import Role
from apps.hr.infrastructure.models import Employee

FIELDS = ('matricule', 'last_name', 'first_name', 'email', 'phone', 'job_title', 'department', 'site', 'hire_date')


def _snapshot(emp: Employee) -> dict:
    return {f: (str(getattr(emp, f)) if getattr(emp, f) is not None else None) for f in (*FIELDS[:-2], 'hire_date', 'is_active')} | {'site': emp.site.name if emp.site else None}


def clean_email(value: str) -> str:
    value = (value or '').strip().lower()
    if value:
        try:
            validate_email(value)
        except DjangoValidationError:
            raise DomainError(f"Adresse e-mail invalide : {value}", 'invalid_email', status_code=400)
    return value


class CreateEmployeeUseCase:
    @transaction.atomic
    def execute(self, *, organization, actor, request=None, **data) -> Employee:
        data['email'] = clean_email(data.get('email', ''))
        data['matricule'] = data['matricule'].strip()
        if Employee.objects.filter(organization=organization, matricule__iexact=data['matricule']).exists():
            raise DomainError(f"Le matricule {data['matricule']} existe déjà dans cette entreprise.", 'duplicate_matricule', status_code=409)
        emp = Employee.objects.create(organization=organization, **data)
        audit.record(audit.Action.EMPLOYEE_CREATE, actor=actor, request=request, obj=emp, after={'organization': organization.name, **_snapshot(emp)})
        return emp


class UpdateEmployeeUseCase:
    @transaction.atomic
    def execute(self, emp: Employee, *, actor, request=None, **data) -> Employee:
        before = _snapshot(emp)
        if 'email' in data:
            data['email'] = clean_email(data['email'])
            if emp.user_id and data['email'] != emp.email.lower():
                raise DomainError("L'adresse e-mail d'un employé qui a un compte ne peut pas être modifiée ici (elle sert d'identifiant).", 'email_locked', status_code=409)
        if 'matricule' in data and data['matricule'].strip().lower() != emp.matricule.lower() \
                and Employee.objects.filter(organization=emp.organization, matricule__iexact=data['matricule'].strip()).exclude(pk=emp.pk).exists():
            raise DomainError(f"Le matricule {data['matricule']} existe déjà dans cette entreprise.", 'duplicate_matricule', status_code=409)
        for k, v in data.items():
            setattr(emp, k, v)
        emp.save()
        if emp.user_id:   # l'identité du compte suit la fiche
            u = emp.user
            u.first_name, u.last_name = emp.first_name, emp.last_name
            if emp.phone:
                u.phone = emp.phone
            u.save(update_fields=['first_name', 'last_name', 'phone', 'updated_at'])
        audit.record(audit.Action.EMPLOYEE_UPDATE, actor=actor, request=request, obj=emp, before=before, after=_snapshot(emp))
        return emp


class SetEmployeeActiveUseCase:
    """Départ / retour d'un employé : jamais de suppression. Le compte suit (désactivé = sessions révoquées)."""

    @transaction.atomic
    def execute(self, emp: Employee, *, active: bool, actor, request=None) -> Employee:
        if emp.is_active == active:
            return emp
        emp.is_active = active
        emp.save(update_fields=['is_active', 'updated_at'])
        if emp.user_id:
            u = emp.user
            u.is_active = active
            if not active:
                u.session_epoch += 1
            u.save(update_fields=['is_active', 'session_epoch', 'updated_at'])
        audit.record(audit.Action.EMPLOYEE_DEACTIVATE, actor=actor, request=request, obj=emp, after={'is_active': active, 'matricule': emp.matricule})
        return emp


class InviteEmployeesUseCase:
    """Envoie une invitation de création de compte (rôle Employé) à chaque employé éligible.
    Retourne le détail : invités, et pour chaque employé écarté la raison (jamais d'échec silencieux)."""

    def execute(self, employees, *, actor, request=None) -> dict:
        invited, skipped = 0, []
        for emp in employees:
            reason = None
            if not emp.is_active:
                reason = "Employé qui a quitté l'entreprise"
            elif emp.user_id:
                reason = 'Compte déjà créé'
            elif not emp.email:
                reason = 'Pas d’adresse e-mail'
            elif User.objects.filter(email__iexact=emp.email).exists():
                reason = 'Un compte existe déjà avec cette adresse (autre entreprise ou cabinet)'
            if reason:
                skipped.append({'matricule': emp.matricule, 'name': emp.full_name, 'reason': reason})
                continue
            try:
                InviteUserUseCase().execute(email=emp.email, role=Role.EMPLOYEE, organization=emp.organization, actor=actor, request=request)
                invited += 1
            except DomainError as e:
                skipped.append({'matricule': emp.matricule, 'name': emp.full_name, 'reason': str(e.detail)})
        return {'invited': invited, 'skipped': skipped}
