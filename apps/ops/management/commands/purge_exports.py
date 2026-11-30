from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.ops.infrastructure.models import OpsExport


class Command(BaseCommand):
    help = "Supprime les exports de réversibilité plus anciens que N jours (ils contiennent toutes les données : à ne pas conserver)."

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=7)

    def handle(self, *a, days, **o):
        n = 0
        for e in OpsExport.objects.filter(created_at__lt=timezone.now() - timedelta(days=days)):
            e.file.delete(save=False)
            e.delete()
            n += 1
        self.stdout.write(f'{n} export(s) supprimé(s).')
