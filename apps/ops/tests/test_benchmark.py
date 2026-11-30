from django.test import TestCase

from apps.ops.application.benchmark import run_benchmark


class BenchmarkTests(TestCase):
    def test_five_site_report_generation_time_meets_target(self):
        """Cible du dossier de réponse : génération d'un rapport de cinq sites en moins de 60 s (conditions : voir apps/ops/application/benchmark.py)."""
        t = run_benchmark(sites=5, questions=160, photos_per_site=6)
        print('\nBENCHMARK', t)
        self.assertEqual(t['volumetry'], {'sites': 5, 'controls': 800, 'photos': 30})
        self.assertEqual(len(t['site_reports']), 5)
        self.assertLess(t['total_report_seconds'], 60)
        self.assertLess(t['group_report']['publish_both_formats'], 30)
        self.assertLess(t['dashboard_seconds'], 10)
