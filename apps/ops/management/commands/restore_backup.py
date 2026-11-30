import os

from django.core.management.base import BaseCommand, CommandError

from apps.ops.application import backup


class Command(BaseCommand):
    help = "Restaure une sauvegarde dans une base ISOLÉE (jamais la base courante) puis la vérifie (effectifs, empreintes, ouverture d'un rapport publié et de ses pièces)."

    def add_arguments(self, parser):
        parser.add_argument('src', help='Dossier backup-AAAAMMJJ-HHMMSS')
        parser.add_argument('--db', required=True, help='Nom de la base à créer (ex. risqueing_restore)')
        parser.add_argument('--files', required=True, help='Dossier où extraire les pièces')
        parser.add_argument('--key', default=os.getenv('BACKUP_ENCRYPTION_KEY', ''))
        parser.add_argument('--no-verify', action='store_true')

    def handle(self, *a, src, db, files, key, no_verify, **o):
        try:
            r = backup.restore_backup(src, target_db=db, files_dir=files, key=key or None)
            self.stdout.write(self.style.SUCCESS(f"Restauré dans « {db} » en {r['duration_seconds']} s."))
            if not no_verify:
                v = backup.verify_restore(src, target_db=db, files_dir=files)
                self.stdout.write(f"Contrôles : {v['checks']}")
                if not v['ok']:
                    raise CommandError('Vérification en échec :\n- ' + '\n- '.join(v['problems']))
                self.stdout.write(self.style.SUCCESS('Vérification réussie : effectifs, empreintes, rapport publié et preuves.'))
        except (backup.OpsError, Exception) as e:  # noqa: BLE001
            if isinstance(e, CommandError):
                raise
            raise CommandError(str(e))
