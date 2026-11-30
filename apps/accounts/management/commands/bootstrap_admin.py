"""Premier administrateur d'un environnement neuf (production). Ne fait rien si un compte existe déjà : sûr à relancer à chaque déploiement."""
import os
import secrets

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User


class Command(BaseCommand):
    help = "Crée le premier compte administrateur s'il n'existe aucun utilisateur. Mot de passe : BOOTSTRAP_ADMIN_PASSWORD ou généré (écrit dans --password-file, jamais affiché)."

    def add_arguments(self, parser):
        parser.add_argument('--email', default=os.getenv('BOOTSTRAP_ADMIN_EMAIL', ''))
        parser.add_argument('--password-file', default='', help='Fichier (permissions 600) où écrire le mot de passe généré')

    def handle(self, *args, email, password_file, **opts):
        if User.objects.exists():
            self.stdout.write('Un compte existe déjà : rien à faire.')
            return
        if not email:
            raise CommandError('Indiquez --email (ou BOOTSTRAP_ADMIN_EMAIL).')
        password = os.getenv('BOOTSTRAP_ADMIN_PASSWORD') or secrets.token_urlsafe(16)
        User.objects.create_superuser(email, password, first_name='Administrateur', last_name='Cabinet')
        if not os.getenv('BOOTSTRAP_ADMIN_PASSWORD'):
            if not password_file:
                raise CommandError('Mot de passe généré : indiquez --password-file pour le récupérer.')
            fd = os.open(password_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as f:
                f.write(f'{email}\n{password}\n')
        self.stdout.write(self.style.SUCCESS(f'Administrateur créé : {email} (changez le mot de passe et activez la 2FA à la première connexion).'))
