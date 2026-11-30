"""Périmètre d'accès par affectation (CdC §1 et R02) — point unique réutilisé par tous les contextes.

- ADMIN : tout le cabinet.
- REVIEWER : les missions dont il est responsable.
- ENGINEER : uniquement les dossiers de site qui lui sont affectés (et leur mission).
"""
from apps.common.roles import Role
from apps.missions.infrastructure.models import Mission, MissionSite


def visible_missions(user):
    qs = Mission.objects.all()
    if user.role == Role.ADMIN:
        return qs
    if user.role == Role.REVIEWER:
        return qs.filter(manager=user)
    return qs.filter(mission_sites__engineer=user).distinct()


def visible_mission_sites(user):
    qs = MissionSite.objects.all()
    if user.role == Role.ADMIN:
        return qs
    if user.role == Role.REVIEWER:
        return qs.filter(mission__manager=user)
    return qs.filter(engineer=user)


def can_manage_mission(user, mission: Mission) -> bool:
    return user.role == Role.ADMIN or (user.role == Role.REVIEWER and mission.manager_id == user.id)


def can_view_mission(user, mission: Mission) -> bool:
    return visible_missions(user).filter(pk=mission.pk).exists()


def can_view_mission_site(user, ms: MissionSite) -> bool:
    return visible_mission_sites(user).filter(pk=ms.pk).exists()


def can_edit_mission_site(user, ms: MissionSite) -> bool:
    """Saisie du dossier : ingénieur affecté ou responsable de la mission (pas l'admin seul)."""
    return ms.engineer_id == user.id or (user.role == Role.REVIEWER and ms.mission.manager_id == user.id)


# ───────── contribution aux données de calcul (capitaux, PE, scénarios…) ─────────
ENGINEER_EDIT_STATES = ('IN_PROGRESS', 'TO_COMPLETE')
MANAGER_EDIT_STATES = ('PREPARATION', 'IN_PROGRESS', 'SUBMITTED', 'TO_COMPLETE')   # figé dès « Validé » / « Publié »


def is_site_manager(user, ms: MissionSite) -> bool:
    """Relecteur responsable de la mission (l'administrateur du cabinet n'est pas vérificateur)."""
    return user.role == Role.REVIEWER and ms.mission.manager_id == user.id


def assert_can_contribute(user, ms: MissionSite):
    from apps.common.exceptions import DomainError
    if is_site_manager(user, ms):
        if ms.status not in MANAGER_EDIT_STATES:
            raise DomainError('Le dossier est validé : ses données sont figées.', 'site_locked')
        return
    if ms.engineer_id == user.id:
        if ms.status not in ENGINEER_EDIT_STATES:
            raise DomainError("Le dossier n'est pas en cours de saisie.", 'site_locked')
        return
    raise DomainError("Seul l'ingénieur affecté ou le responsable de la mission peut saisir ces données.", 'forbidden', status_code=403)


def assert_site_manager(user, ms: MissionSite):
    from apps.common.exceptions import DomainError
    if not is_site_manager(user, ms):
        raise DomainError('Réservé au responsable de la mission.', 'forbidden', status_code=403)
