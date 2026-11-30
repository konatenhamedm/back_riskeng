from rest_framework.permissions import SAFE_METHODS

from apps.common.permissions import IsActiveStaff
from apps.common.roles import Role
from apps.missions.application import access


class MissionPermission(IsActiveStaff):
    """Lecture : tout profil dans son périmètre. Écriture : admin ou responsable de la mission (vérifié à l'objet)."""

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        if request.method in SAFE_METHODS:
            return True
        return request.user.role in (Role.ADMIN, Role.REVIEWER)

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return access.can_view_mission(request.user, obj)
        return access.can_manage_mission(request.user, obj)


class MissionSitePermission(IsActiveStaff):
    """Accès à un dossier : refus (403) pour tout utilisateur hors affectation, y compris par URL directe."""

    def has_object_permission(self, request, view, obj):
        if not access.can_view_mission_site(request.user, obj):
            return False
        if request.method in SAFE_METHODS:
            return True
        return access.can_manage_mission(request.user, obj.mission)
