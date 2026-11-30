import io
import os
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from apps.accounts.models import User


class EnsureSuperadminTests(TestCase):
    def run_cmd(self, stdin='', **kw):
        out = io.StringIO()
        with mock.patch('sys.stdin', io.StringIO(stdin)):
            call_command('ensure_superadmin', stdout=out, **kw)
        return out.getvalue()

    def test_creates_a_super_admin_from_stdin_and_never_echoes_the_password(self):
        out = self.run_cmd('Secret-1!\n', email='Boss@Example.test', password_stdin=True)
        self.assertNotIn('Secret-1!', out)
        u = User.objects.get(email='boss@example.test')
        self.assertEqual((u.role, u.is_superuser, u.is_staff, u.is_active), ('ADMIN', True, True, True))
        self.assertTrue(u.check_password('Secret-1!'))

    def test_is_idempotent_and_repairs_an_existing_account(self):
        User.objects.create_user('boss@example.test', 'old', role='ENGINEER', is_active=False)
        out = self.run_cmd('New-pass-2\n', email='boss@example.test', password_stdin=True)
        self.assertIn('mis à jour', out)
        u = User.objects.get(email='boss@example.test')
        self.assertEqual((u.role, u.is_superuser, u.is_active), ('ADMIN', True, True))
        self.assertTrue(u.check_password('New-pass-2'))
        self.assertEqual(User.objects.count(), 1)

    def test_password_from_environment_and_missing_password(self):
        with mock.patch.dict(os.environ, {'SUPERADMIN_PASSWORD': 'Env-pass-3'}):
            self.run_cmd(email='e@x.test')
        self.assertTrue(User.objects.get(email='e@x.test').check_password('Env-pass-3'))
        with mock.patch.dict(os.environ, {'SUPERADMIN_PASSWORD': ''}), self.assertRaises(CommandError):
            self.run_cmd(email='z@x.test')
