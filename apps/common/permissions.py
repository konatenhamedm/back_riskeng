from rest_framework.permissions import SAFE_METHODS, BasePermission

from .roles import Role


class IsActiveStaff(BasePermission):
    """Utilisateur authentifié et actif (comptes sur invitation uniquement)."""

    message = 'Accès refusé.'

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active)


class RoleBasedPermission(IsActiveStaff):
    """Rôles par méthode : `read_roles` (GET/HEAD/OPTIONS), `write_roles` (autres) déclarés sur la vue."""

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        roles = view.read_roles if request.method in SAFE_METHODS else view.write_roles
        return request.user.role in roles


def roles_permission(*roles) -> type[BasePermission]:
    class _RolesPermission(IsActiveStaff):
        def has_permission(self, request, view):
            return super().has_permission(request, view) and request.user.role in roles

    _RolesPermission.__name__ = 'Roles_' + '_'.join(str(r) for r in roles)
    return _RolesPermission


class CanSignTechnicalOpinion(IsActiveStaff):
    """Le rôle administratif seul ne donne pas le droit de signer un avis technique (CdC §1)."""

    message = "Vous n'avez pas l'habilitation de signature d'avis technique."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.can_sign_technical_opinion


__all__ = ['IsActiveStaff', 'RoleBasedPermission', 'roles_permission', 'CanSignTechnicalOpinion', 'Role']
