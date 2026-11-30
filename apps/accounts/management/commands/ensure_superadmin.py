"""Crée ou met à jour un super-administrateur (idempotent). Le mot de passe n'est JAMAIS un argument de ligne de commande
(visible dans `ps` et l'historique) : variable SUPERADMIN_PASSWORD ou entrée standard (--password-stdin)."""
import os
import sys

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.common.roles import Role


class Command(BaseCommand):
    help = "Crée (ou remet à jour) un compte ADMIN super-utilisateur : --email + mot de passe via SUPERADMIN_PASSWORD ou --password-stdin."

    def add_arguments(self, parser):
        parser.add_argument('--email', required=True)
        parser.add_argument('--password-stdin', action='store_true', help='Lit le mot de passe sur l’entrée standard')
        parser.add_argument('--first-name', default='')
        parser.add_argument('--last-name', default='')

    def handle(self, *a, email, password_stdin, first_name, last_name, **o):
        password = sys.stdin.readline().rstrip('\r\n') if password_stdin else os.getenv('SUPERADMIN_PASSWORD', '')
        if not password:
            raise CommandError('Mot de passe absent : utilisez --password-stdin ou SUPERADMIN_PASSWORD.')
        email = email.strip().lower()
        user = User.objects.filter(email__iexact=email).first()
        created = user is None
        if created:
            user = User.objects.create_superuser(email, password, first_name=first_name or 'Super', last_name=last_name or 'Admin')
        else:
            user.role, user.is_staff, user.is_superuser, user.is_active = Role.ADMIN, True, True, True
            user.set_password(password)
            user.save()
        # Révoque les sessions existantes d'un compte dont le mot de passe vient de changer (si le modèle le prévoit)
        if not created and hasattr(user, 'session_epoch'):
            user.session_epoch += 1
            user.save(update_fields=['session_epoch'])
        self.stdout.write(self.style.SUCCESS(f"Super-administrateur {'créé' if created else 'mis à jour'} : {email} (activez la 2FA à la première connexion)."))
