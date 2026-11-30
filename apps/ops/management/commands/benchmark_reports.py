import json

from django.core.management.base import BaseCommand

from apps.ops.application.benchmark import run_benchmark


class Command(BaseCommand):
    help = "Mesure le temps de génération des rapports sur un jeu synthétique (5 sites × 160 contrôles). Les données créées sont supprimées ensuite. À lancer sur un environnement de TEST."

    def add_arguments(self, parser):
        parser.add_argument('--sites', type=int, default=5)
        parser.add_argument('--questions', type=int, default=160)
        parser.add_argument('--photos', type=int, default=6)

    def handle(self, *a, sites, questions, photos, **o):
        self.stdout.write(json.dumps(run_benchmark(sites=sites, questions=questions, photos_per_site=photos), indent=1, ensure_ascii=False))
