from django.core.management.base import BaseCommand

from apps.ops.application.pilot import build_pilot_workbook


class Command(BaseCommand):
    help = "Génère un classeur pilote FICTIF (5 sites, 160 contrôles = 800 lignes) pour tester l'import et la recette R08."

    def add_arguments(self, parser):
        parser.add_argument('path', nargs='?', default='jeu_pilote_fictif.xlsx')

    def handle(self, *a, path, **o):
        self.stdout.write(str(build_pilot_workbook(path)) + f' -> {path}')
