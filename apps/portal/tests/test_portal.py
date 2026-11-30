import io

from django.core import mail
from django.utils import timezone
from pypdf import PdfReader
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.portal.infrastructure.models import ShareLink
from apps.reporting.tests.helpers import ReportBase

P = '/api/v1/portal'


class PortalTests(ReportBase):
    def setUp(self):
        super().setUp()
        self.rep = self.publish_site(self.ms)
        self.as_user(self.rev)

    def share(self, **kw):
        body = {'report': self.rep['id'], 'recipient_email': 'Client@Assureur.test', 'recipient_name': 'Mme Koffi', **kw}
        r = self.client.post(f'{P}/shares/', body, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        return r.data

    def public(self):
        return APIClient()        # anonyme

    def test_share_open_and_encrypted_download(self):
        s = self.share()
        self.assertEqual(len(s['access_code']), 8)
        self.assertIn('/portail/', s['url'])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(s['url'], mail.outbox[0].body)
        self.assertNotIn(s['access_code'], mail.outbox[0].body)                 # le code ne voyage jamais avec le lien
        token = s['url'].rsplit('/', 1)[1]
        row = ShareLink.objects.get(pk=s['id'])
        self.assertNotIn(token, (row.token_hash, row.code_hash))                # ni jeton ni code en clair en base
        anon = self.public()
        info = anon.post(f'{P}/open/', {'token': token, 'code': s['access_code'].lower()}, format='json')   # insensible à la casse
        self.assertEqual(info.status_code, 200, info.data)
        self.assertEqual((info.data['edition'], info.data['formats']), (1, ['PDF']))
        d = anon.post(f'{P}/download/', {'token': token, 'code': s['access_code'], 'fmt': 'PDF'}, format='json')
        self.assertEqual(d.status_code, 200)
        reader = PdfReader(io.BytesIO(d.content))
        self.assertTrue(reader.is_encrypted)                                       # PDF chiffré (AES-256) avec le code
        self.assertEqual(reader.decrypt(s['access_code']).name in ('USER_PASSWORD', 'OWNER_PASSWORD'), True)
        self.assertIn('Rapport de visite de risques', reader.pages[0].extract_text() + reader.pages[1].extract_text())
        self.assertEqual(ShareLink.objects.get(pk=s['id']).downloads, 1)
        for a in ('SHARE_CREATE', 'PORTAL_OPEN', 'PORTAL_DOWNLOAD'):
            self.assertEqual(AuditLog.objects.filter(action=a).count(), 1, a)

    def test_wrong_code_locks_after_five_failures_and_manager_can_reset(self):
        s = self.share()
        token = s['url'].rsplit('/', 1)[1]
        anon = self.public()
        for _ in range(5):
            r = anon.post(f'{P}/open/', {'token': token, 'code': 'WRONG123'}, format='json')
            self.assertEqual((r.status_code, r.data['code']), (403, 'portal_denied'))
        self.assertEqual(anon.post(f'{P}/open/', {'token': token, 'code': s['access_code']}, format='json').status_code, 403)   # verrouillé même avec le bon code
        self.assertIsNotNone(ShareLink.objects.get(pk=s['id']).locked_at)
        new = self.client.post(f"{P}/shares/{s['id']}/reset-code/").data['access_code']
        self.assertEqual(anon.post(f'{P}/open/', {'token': token, 'code': new}, format='json').status_code, 200)

    def test_unknown_token_gives_the_same_error(self):
        r = self.public().post(f'{P}/open/', {'token': 'nope', 'code': 'AAAAAAAA'}, format='json')
        self.assertEqual((r.status_code, r.data['code']), (403, 'portal_denied'))

    def test_revoked_expired_and_exhausted(self):
        s = self.share(max_downloads=1, formats=['PDF', 'DOCX'])
        token, code = s['url'].rsplit('/', 1)[1], s['access_code']
        anon = self.public()
        self.assertEqual(anon.post(f'{P}/download/', {'token': token, 'code': code, 'fmt': 'DOCX'}, format='json').status_code, 200)
        r = anon.post(f'{P}/download/', {'token': token, 'code': code, 'fmt': 'PDF'}, format='json')
        self.assertEqual((r.status_code, r.data['code']), (403, 'downloads_exhausted'))
        s2 = self.share()
        t2, c2 = s2['url'].rsplit('/', 1)[1], s2['access_code']
        ShareLink.objects.filter(pk=s2['id']).update(expires_at=timezone.now())
        self.assertEqual(anon.post(f'{P}/open/', {'token': t2, 'code': c2}, format='json').status_code, 403)
        s3 = self.share()
        t3, c3 = s3['url'].rsplit('/', 1)[1], s3['access_code']
        self.assertEqual(self.client.post(f"{P}/shares/{s3['id']}/revoke/").data['status'], 'revoked')
        self.assertEqual(anon.post(f'{P}/open/', {'token': t3, 'code': c3}, format='json').status_code, 403)

    def test_format_not_shared(self):
        s = self.share()
        r = self.public().post(f'{P}/download/', {'token': s['url'].rsplit('/', 1)[1], 'code': s['access_code'], 'fmt': 'DOCX'}, format='json')
        self.assertEqual((r.status_code, r.data['code']), (404, 'format_not_shared'))

    def test_only_the_missions_manager_shares_and_only_published(self):
        for u in (self.e1, self.e2):
            self.as_user(u)
            r = self.client.post(f'{P}/shares/', {'report': self.rep['id'], 'recipient_email': 'a@b.test'}, format='json')
            self.assertEqual(r.status_code, 403)
        self.as_user(self.rev)
        draft = self.new_report(self.other, self.rev)
        r = self.client.post(f'{P}/shares/', {'report': draft['id'], 'recipient_email': 'a@b.test'}, format='json')
        self.assertEqual((r.status_code, r.data['code']), (422, 'not_published'))

    def test_engineer_cannot_list_shares(self):
        self.share()
        self.as_user(self.e1)
        self.assertEqual(self.client.get(f'{P}/shares/').data['count'], 0)
