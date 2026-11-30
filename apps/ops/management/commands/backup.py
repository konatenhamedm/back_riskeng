import os

from django.core.management.base import BaseCommand, CommandError

from apps.ops.application import backup


class Command(BaseCommand):
    help = "Sauvegarde la base PostgreSQL et les pièces (manifeste d'intégrité ; chiffrement avec BACKUP_ENCRYPTION_KEY ou --key)."

    def add_arguments(self, parser):
        parser.add_argument('--out', default='backups', help='Dossier de destination')
        parser.add_argument('--key', default=os.getenv('BACKUP_ENCRYPTION_KEY', ''), help='Clé Fernet : chiffre la sauvegarde')

    def handle(self, *a, out, key, **o):
        try:
            m = backup.create_backup(out, key=key or None)
        except backup.OpsError as e:
            raise CommandError(str(e))
        self.stdout.write(self.style.SUCCESS(f"Sauvegarde créée : {m['path']} ({m['duration_seconds']} s, chiffrée : {'oui' if m['encrypted'] else 'non'})"))
        self.stdout.write('Effectifs : ' + ', '.join(f'{k}={v}' for k, v in m['tables'].items() if v))
