import os
import stat
import tempfile
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from apps.accounts.models import User


class BootstrapAdminTests(TestCase):
    def run_cmd(self, **kw):
        out = StringIO()
        call_command('bootstrap_admin', stdout=out, **kw)
        return out.getvalue()

    def test_creates_the_first_admin_with_a_private_password_file_and_never_prints_it(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'BOOTSTRAP_ADMIN_PASSWORD': ''}):
            f = os.path.join(d, 'first-admin.txt')
            out = self.run_cmd(email='admin@riskeng.test', password_file=f)
            email, pw = open(f).read().split()
            self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o600)
            self.assertNotIn(pw, out)
            u = User.objects.get(email='admin@riskeng.test')
            self.assertEqual(u.role, 'ADMIN')
            self.assertTrue(u.check_password(pw))

    def test_does_nothing_when_an_account_exists(self):
        User.objects.create_user('x@y.test', 'pw', role='ENGINEER')
        self.assertIn('rien à faire', self.run_cmd(email='admin@riskeng.test', password_file='/nonexistent'))
        self.assertEqual(User.objects.count(), 1)

    def test_requires_an_email_and_a_file_for_a_generated_password(self):
        with self.assertRaises(CommandError):
            self.run_cmd(email='', password_file='')
        with mock.patch.dict(os.environ, {'BOOTSTRAP_ADMIN_PASSWORD': ''}), self.assertRaises(CommandError):
            self.run_cmd(email='a@b.test', password_file='')
