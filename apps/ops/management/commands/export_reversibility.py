from django.core.management.base import BaseCommand

from apps.ops.application import reversibility


class Command(BaseCommand):
    help = "Génère l'export de réversibilité (données structurées, relations, identifiants, pièces originales, rapports publiés) et le vérifie."

    def add_arguments(self, parser):
        parser.add_argument('path', nargs='?', default='export_reversibilite.zip')

    def handle(self, *a, path, **o):
        m = reversibility.build_export(path)
        v = reversibility.verify_export(path)
        self.stdout.write(self.style.SUCCESS(f"Export : {path} — {m['total_records']} enregistrements, {len(m['files'])} fichiers ; intégrité : {'OK' if v['ok'] else v['problems']}"))
