import json
import uuid

from django.db import IntegrityError, transaction
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from apps.common.exceptions import DomainError
from apps.common.infrastructure.models import ClientMutation

HEADER = 'X-Client-Mutation'


def run_idempotent(request, run):
    """Exécute `run()` une seule fois par (utilisateur, X-Client-Mutation). Seules les réponses 2xx sont mémorisées :
    un conflit (409) ou une erreur se rejouent normalement."""
    raw = request.headers.get(HEADER)
    if not raw:
        return run()
    try:
        key = uuid.UUID(raw)
    except ValueError:
        raise DomainError(f'{HEADER} doit être un UUID.', 'invalid_client_mutation', status_code=400)
    prior = ClientMutation.objects.filter(user=request.user, client_uuid=key).first()
    if prior:
        resp = Response(prior.body, status=prior.status)
        resp['X-Replayed'] = 'true'
        return resp
    resp = run()
    if 200 <= resp.status_code < 300:
        body = json.loads(JSONRenderer().render(resp.data)) if resp.data is not None else None
        try:
            with transaction.atomic():
                ClientMutation.objects.create(client_uuid=key, user=request.user, method=request.method, path=request.path[:300], status=resp.status_code, body=body)
        except IntegrityError:
            pass  # envoi concurrent du même identifiant : le premier gagne
    return resp


def client_id(request):
    """Identifiant fourni par le client pour une CRÉATION (saisie hors connexion : l'objet porte son id avant d'exister sur le serveur).
    Absent → None ; invalide → 400."""
    raw = request.data.get('id') if hasattr(request.data, 'get') else None
    if raw in (None, ''):
        return None
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        raise DomainError("« id » doit être un UUID.", 'invalid_client_id', status_code=400)


def existing_for_client_id(model, pk, same_scope: bool):
    """Rejeu d'une création : renvoie l'objet déjà créé avec cet id (même périmètre), lève 409 si l'id est pris ailleurs, sinon None."""
    if pk is None:
        return None
    obj = model.objects.filter(pk=pk).first()
    if obj is None:
        return None
    if not same_scope(obj):
        raise DomainError('Cet identifiant est déjà utilisé.', 'client_id_taken', status_code=409)
    return obj
