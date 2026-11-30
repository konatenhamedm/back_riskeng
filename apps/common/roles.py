from django.db import models


class Role(models.TextChoices):
    ADMIN = 'ADMIN', 'Administrateur du cabinet'
    REVIEWER = 'REVIEWER', 'Responsable de mission / relecteur'
    ENGINEER = 'ENGINEER', 'Ingénieur terrain'


ADMIN_ROLES = (Role.ADMIN,)
REVIEW_ROLES = (Role.ADMIN, Role.REVIEWER)  # l'admin administre ; la validation métier exige en plus l'habilitation (cf. permissions)
ALL_ROLES = (Role.ADMIN, Role.REVIEWER, Role.ENGINEER)
