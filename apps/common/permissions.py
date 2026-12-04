from rest_framework.permissions import SAFE_METHODS, BasePermission

from .roles import STAFF_ROLES, Role


class IsActiveUser(BasePermission):
    """Utilisateur authentifié et actif, tous profils confondus (profil, mot de passe, double authentification)."""

    message = 'Accès refusé.'

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active)


class IsActiveStaff(IsActiveUser):
    """Membre du cabinet (admin, relecteur, ingénieur). Les profils RH et Employé des entreprises assurées en sont exclus :
    toute vue qui n'est pas explicitement ouverte à ces profils leur est fermée par défaut."""

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.role in STAFF_ROLES


class RoleBasedPermission(IsActiveUser):
    """Rôles par méthode : `read_roles` (GET/HEAD/OPTIONS), `write_roles` (autres) déclarés sur la vue."""

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        roles = view.read_roles if request.method in SAFE_METHODS else view.write_roles
        return request.user.role in roles


def roles_permission(*roles) -> type[BasePermission]:
    class _RolesPermission(IsActiveUser):
        def has_permission(self, request, view):
            return super().has_permission(request, view) and request.user.role in roles

    _RolesPermission.__name__ = 'Roles_' + '_'.join(str(r) for r in roles)
    return _RolesPermission


class CanSignTechnicalOpinion(IsActiveStaff):
    """Le rôle administratif seul ne donne pas le droit de signer un avis technique (CdC §1)."""

    message = "Vous n'avez pas l'habilitation de signature d'avis technique."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.can_sign_technical_opinion


__all__ = ['IsActiveUser', 'IsActiveStaff', 'RoleBasedPermission', 'roles_permission', 'CanSignTechnicalOpinion', 'Role']
