from django.core.cache import cache
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.common.roles import Role

PWD = 'Mot-de-passe-solide-1'


class AuthTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user('admin@r.test', PWD, first_name='A', last_name='Admin', role=Role.ADMIN)
        self.eng = User.objects.create_user('eng@r.test', PWD, first_name='E', last_name='Eng', role=Role.ENGINEER)

    def login(self, email, pwd=PWD):
        return self.client.post('/api/v1/auth/login/', {'email': email, 'password': pwd}, format='json')

    def test_login_and_me(self):
        r = self.login('eng@r.test')
        self.assertEqual(r.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(self.client.get('/api/v1/auth/me/').data['role'], Role.ENGINEER)

    def test_bad_password_then_lockout(self):
        for _ in range(5):
            self.assertEqual(self.login('eng@r.test', 'faux').status_code, 401)
        self.assertEqual(self.login('eng@r.test').status_code, 429)

    def test_engineer_cannot_manage_users(self):
        r = self.login('eng@r.test')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(self.client.get('/api/v1/auth/users/').status_code, 403)

    def test_admin_creates_and_deactivation_revokes_session(self):
        a = self.login('admin@r.test')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {a.data['access']}")
        r = self.client.post('/api/v1/auth/users/', {'email': 'n@r.test', 'first_name': 'N', 'last_name': 'N',
                                                      'role': Role.ENGINEER, 'password': PWD}, format='json')
        self.assertEqual(r.status_code, 201)
        e = self.login('eng@r.test')
        self.client.post(f"/api/v1/auth/users/{self.eng.pk}/deactivate/")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {e.data['access']}")
        self.assertEqual(self.client.get('/api/v1/auth/me/').status_code, 401)
