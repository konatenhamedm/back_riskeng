"""Erreurs métier et format d'erreur API uniforme : {"detail": "...", "code": "..."}."""
from django.db.models.deletion import ProtectedError
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler


class DomainError(APIException):
    """Violation d'une règle métier. `code` est stable et exploitable par le front."""

    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_detail = 'Opération refusée.'
    default_code = 'domain_error'

    def __init__(self, detail=None, code=None, status_code=None, extra=None):
        super().__init__(detail, code)
        if status_code:
            self.status_code = status_code
        self.extra = extra or {}


class ConflictError(DomainError):
    """Modification concurrente : le client doit arbitrer (HTTP 409)."""

    status_code = status.HTTP_409_CONFLICT
    default_code = 'concurrent_modification'
    default_detail = "Cet élément a été modifié par quelqu'un d'autre."


def api_exception_handler(exc, context):
    if isinstance(exc, ProtectedError):
        return Response({'detail': 'Suppression impossible : des éléments y sont rattachés.', 'code': 'protected'},
                        status=status.HTTP_409_CONFLICT)
    response = exception_handler(exc, context)
    if response is None:
        return None
    if isinstance(exc, DomainError):
        response.data = {'detail': str(exc.detail), 'code': exc.get_codes(), **exc.extra}
    elif isinstance(response.data, dict) and 'detail' in response.data and 'code' not in response.data:
        response.data['code'] = getattr(exc, 'default_code', 'error')
    return response
