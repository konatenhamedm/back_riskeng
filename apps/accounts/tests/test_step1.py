import re

import pyotp
from django.core import mail
from django.core.cache import cache
from rest_framework.test import APITestCase

from apps.accounts.infrastructure import mfa
from apps.accounts.models import AuditLog, User
from apps.common.roles import Role

PWD = 'Mot-de-passe-solide-1'
NEW = 'Autre-mot-de-passe-9'


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user('admin@r.test', PWD, first_name='A', last_name='Admin', role=Role.ADMIN)
        self.eng = User.objects.create_user('eng@r.test', PWD, first_name='E', last_name='Eng', role=Role.ENGINEER)

    def login(self, email, pwd=PWD, **extra):
        return self.client.post('/api/v1/auth/login/', {'email': email, 'password': pwd, **extra}, format='json')

    def auth(self, email='admin@r.test'):
        r = self.login(email)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        return r


class InvitationTests(Base):
    def test_invite_accept_flow(self):
        self.auth()
        r = self.client.post('/api/v1/auth/invitations/', {'email': 'new@r.test', 'role': Role.ENGINEER}, format='json')
        self.assertEqual(r.status_code, 201)
        token = re.search(r'token=(\S+)', mail.outbox[0].body).group(1)
        self.client.credentials()
        bad = self.client.post('/api/v1/auth/accept-invitation/', {'token': 'x', 'password': NEW, 'first_name': 'N', 'last_name': 'N'}, format='json')
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post('/api/v1/auth/accept-invitation/', {'token': token, 'password': NEW, 'first_name': 'N', 'last_name': 'N'}, format='json')
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(self.login('new@r.test', NEW).status_code, 200)
        reuse = self.client.post('/api/v1/auth/accept-invitation/', {'token': token, 'password': NEW, 'first_name': 'N', 'last_name': 'N'}, format='json')
        self.assertEqual(reuse.status_code, 400)

    def test_weak_password_rejected(self):
        self.auth()
        self.client.post('/api/v1/auth/invitations/', {'email': 'w@r.test', 'role': Role.ENGINEER}, format='json')
        token = re.search(r'token=(\S+)', mail.outbox[0].body).group(1)
        self.client.credentials()
        r = self.client.post('/api/v1/auth/accept-invitation/', {'token': token, 'password': '12345', 'first_name': 'N', 'last_name': 'N'}, format='json')
        self.assertEqual(r.data['code'], 'weak_password')

    def test_only_admin_invites(self):
        self.auth('eng@r.test')
        self.assertEqual(self.client.post('/api/v1/auth/invitations/', {'email': 'x@r.test', 'role': Role.ENGINEER}, format='json').status_code, 403)


class PasswordTests(Base):
    def test_reset_flow_revokes_sessions(self):
        old = self.login('eng@r.test')
        self.client.post('/api/v1/auth/password-reset/', {'email': 'eng@r.test'}, format='json')
        self.client.post('/api/v1/auth/password-reset/', {'email': 'inconnu@r.test'}, format='json')  # pas d'énumération
        self.assertEqual(len(mail.outbox), 1)
        m = re.search(r'uid=(\S+)&token=(\S+)', mail.outbox[0].body)
        r = self.client.post('/api/v1/auth/password-reset/confirm/', {'uid': m.group(1), 'token': m.group(2), 'password': NEW}, format='json')
        self.assertEqual(r.status_code, 204)
        self.assertEqual(self.login('eng@r.test', NEW).status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {old.data['access']}")
        self.assertEqual(self.client.get('/api/v1/auth/me/').status_code, 401)
        again = self.client.post('/api/v1/auth/password-reset/confirm/', {'uid': m.group(1), 'token': m.group(2), 'password': PWD}, format='json')
        self.assertEqual(again.status_code, 400)  # jeton à usage unique

    def test_change_password(self):
        self.auth('eng@r.test')
        self.assertEqual(self.client.post('/api/v1/auth/change-password/', {'old_password': 'faux', 'new_password': NEW}, format='json').status_code, 400)
        r = self.client.post('/api/v1/auth/change-password/', {'old_password': PWD, 'new_password': NEW}, format='json')
        self.assertEqual(r.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(self.client.get('/api/v1/auth/me/').status_code, 200)


class MfaTests(Base):
    def test_admin_mfa_flow(self):
        self.auth()
        self.assertTrue(self.client.get('/api/v1/auth/me/').data['mfa_setup_required'])
        secret = self.client.post('/api/v1/auth/mfa/setup/').data['secret']
        self.assertEqual(self.client.post('/api/v1/auth/mfa/enable/', {'code': '000000'}, format='json').status_code, 400)
        self.assertEqual(self.client.post('/api/v1/auth/mfa/enable/', {'code': pyotp.TOTP(secret).now()}, format='json').status_code, 200)
        self.admin.refresh_from_db()
        self.assertNotEqual(self.admin.mfa_secret, secret)  # chiffré au repos
        self.assertEqual(mfa.decrypt(self.admin.mfa_secret), secret)
        self.client.credentials()
        self.assertEqual(self.login('admin@r.test').data['code'], 'otp_required')
        self.assertEqual(self.login('admin@r.test', otp='000000').data['code'], 'invalid_otp')
        self.assertEqual(self.login('admin@r.test', otp=pyotp.TOTP(secret).now()).status_code, 200)

    def test_admin_resets_other_user_mfa(self):
        self.auth()
        self.eng.mfa_enabled, self.eng.mfa_secret = True, mfa.encrypt('JBSWY3DPEHPK3PXP')
        self.eng.save()
        self.assertEqual(self.client.post(f'/api/v1/auth/users/{self.eng.pk}/reset-mfa/').status_code, 200)
        self.assertFalse(User.objects.get(pk=self.eng.pk).mfa_enabled)
        self.assertEqual(self.client.post(f'/api/v1/auth/users/{self.admin.pk}/reset-mfa/').status_code, 400)


class AuditAndUsersTests(Base):
    def test_audit_trail(self):
        self.auth()
        self.client.patch(f'/api/v1/auth/users/{self.eng.pk}/', {'role': Role.REVIEWER, 'can_sign_technical_opinion': True}, format='json')
        self.client.post(f'/api/v1/auth/users/{self.eng.pk}/deactivate/')
        actions = set(AuditLog.objects.values_list('action', flat=True))
        self.assertTrue({'LOGIN', 'ROLE_CHANGE', 'USER_DEACTIVATE'} <= actions)
        log = AuditLog.objects.get(action='ROLE_CHANGE')
        self.assertEqual((log.before, log.after), ({'role': 'ENGINEER'}, {'role': 'REVIEWER'}))
        self.assertEqual(self.client.get('/api/v1/auth/audit/?action=ROLE_CHANGE').data['count'], 1)

    def test_failed_login_audited_and_audit_immutable(self):
        self.login('eng@r.test', 'faux')
        entry = AuditLog.objects.get(action='LOGIN_FAILED')
        with self.assertRaises(PermissionError):
            entry.save()
        with self.assertRaises(PermissionError):
            entry.delete()

    def test_audit_forbidden_for_non_admin(self):
        self.auth('eng@r.test')
        self.assertEqual(self.client.get('/api/v1/auth/audit/').status_code, 403)

    def test_no_self_deactivation_or_role_change(self):
        self.auth()
        self.assertEqual(self.client.post(f'/api/v1/auth/users/{self.admin.pk}/deactivate/').status_code, 422)
        self.assertEqual(self.client.patch(f'/api/v1/auth/users/{self.admin.pk}/', {'role': Role.ENGINEER}, format='json').status_code, 422)
