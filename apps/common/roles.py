from django.db import models


class Role(models.TextChoices):
    ADMIN = 'ADMIN', 'Administrateur du cabinet'
    REVIEWER = 'REVIEWER', 'Responsable de mission / relecteur'
    ENGINEER = 'ENGINEER', 'Ingénieur terrain'
    HR = 'HR', 'Responsable RH (entreprise assurée)'
    EMPLOYEE = 'EMPLOYEE', 'Employé (entreprise assurée)'


ADMIN_ROLES = (Role.ADMIN,)
REVIEW_ROLES = (Role.ADMIN, Role.REVIEWER)  # l'admin administre ; la validation métier exige en plus l'habilitation (cf. permissions)
ALL_ROLES = (Role.ADMIN, Role.REVIEWER, Role.ENGINEER)
# Membres du cabinet : seuls ces profils accèdent aux missions, dossiers, rapports… Les profils RH et Employé relèvent des entreprises assurées.
STAFF_ROLES = ALL_ROLES
HR_ROLES = (Role.ADMIN, Role.HR)
