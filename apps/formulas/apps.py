from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _seed(sender, **kwargs):
    from apps.formulas.application.service import ensure_builtin
    ensure_builtin()


class FormulasConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.formulas'

    def ready(self):
        post_migrate.connect(_seed, sender=self)
