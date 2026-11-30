from django.db import transaction

from apps.common.infrastructure.models import next_value
from apps.directory.infrastructure.models import Site


class CreateSiteUseCase:
    """Crée un établissement avec son identifiant permanent SITE-000001 (jamais réutilisé)."""

    @transaction.atomic
    def execute(self, **fields) -> Site:
        return Site.objects.create(permanent_code=f'SITE-{next_value("site"):06d}', **fields)
