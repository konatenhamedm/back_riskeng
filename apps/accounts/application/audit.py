"""Service de journalisation : qui a fait quoi, quand (CdC §6)."""
from apps.accounts.infrastructure.models import AuditLog


class Action:
    LOGIN = 'LOGIN'
    LOGIN_FAILED = 'LOGIN_FAILED'
    LOGOUT = 'LOGOUT'
    USER_CREATE = 'USER_CREATE'
    USER_INVITE = 'USER_INVITE'
    INVITE_ACCEPT = 'INVITE_ACCEPT'
    ROLE_CHANGE = 'ROLE_CHANGE'
    USER_DEACTIVATE = 'USER_DEACTIVATE'
    PASSWORD_CHANGE = 'PASSWORD_CHANGE'
    PASSWORD_RESET = 'PASSWORD_RESET'
    MFA_ENABLE = 'MFA_ENABLE'
    MFA_DISABLE = 'MFA_DISABLE'
    MISSION_CREATE = 'MISSION_CREATE'
    ASSIGN = 'ASSIGN'
    TRANSITION = 'TRANSITION'
    VALIDATE = 'VALIDATE'
    VALUE_EDIT = 'VALUE_EDIT'
    PUBLISH = 'PUBLISH'
    DOWNLOAD_SENSITIVE = 'DOWNLOAD_SENSITIVE'
    EMPLOYEE_CREATE = 'EMPLOYEE_CREATE'
    EMPLOYEE_UPDATE = 'EMPLOYEE_UPDATE'
    EMPLOYEE_DEACTIVATE = 'EMPLOYEE_DEACTIVATE'
    EMPLOYEE_IMPORT = 'EMPLOYEE_IMPORT'
    HR_ACCESS_GRANT = 'HR_ACCESS_GRANT'
    HR_ACCESS_REVOKE = 'HR_ACCESS_REVOKE'


def client_meta(request) -> dict:
    if request is None:
        return {}
    req = getattr(request, '_request', request)
    return {'ip': req.META.get('REMOTE_ADDR') or None, 'user_agent': req.META.get('HTTP_USER_AGENT', '')[:255]}


def record(action: str, *, actor=None, request=None, obj=None, object_type='', object_id='', before=None, after=None, actor_email=''):
    if obj is not None:
        object_type = object_type or obj.__class__.__name__
        object_id = object_id or str(obj.pk)
    actor = actor if getattr(actor, 'is_authenticated', False) else None
    return AuditLog.objects.create(
        actor=actor, actor_email=(actor.email if actor else actor_email), action=action,
        object_type=object_type, object_id=object_id, before=before, after=after, **client_meta(request),
    )
