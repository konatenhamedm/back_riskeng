import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from apps.accounts.models import AuditLog
from apps.evidence.infrastructure.models import Evidence
from apps.inspections.tests.helpers import FieldBase, jpeg


class R03FieldWorkTests(FieldBase):
    """R03 — photo depuis une tablette, coupure réseau pendant l'envoi, relance : une seule preuve, rattachée au bon constat."""

    def setUp(self):
        super().setUp()
        self.as_user(self.e1)
        self.c1, self.c2 = self.control('INC-01'), self.control('INC-02')

    def test_resend_after_network_cut_creates_a_single_evidence_on_the_right_control(self):
        key = uuid.uuid4()
        first = self.upload([self.c1['id']], client_uuid=key, caption='Centrale incendie')
        self.assertEqual(first.status_code, 201, first.data)
        resend = self.upload([self.c1['id']], client_uuid=key, caption='Centrale incendie')  # le client n'a pas reçu la réponse : il relance
        self.assertEqual(resend.status_code, 200)
        self.assertEqual(resend['X-Replayed'], 'true')
        self.assertEqual(resend.data['id'], first.data['id'])
        self.assertEqual(Evidence.objects.count(), 1)
        self.assertEqual(Evidence.objects.get().controls.count(), 1)
        self.assertEqual(self.control('INC-01')['evidence_ids'], [first.data['id']])
        self.assertEqual(self.control('INC-02')['evidence_ids'], [])

    def test_one_evidence_can_serve_several_controls_of_the_same_dossier(self):
        r = self.upload([self.c1['id'], self.c2['id']])
        self.assertEqual(sorted(str(x) for x in r.data['controls']), sorted([self.c1['id'], self.c2['id']]))
        self.assertEqual(Evidence.objects.count(), 1)
        self.assertEqual(self.control('INC-02')['evidence_ids'], [r.data['id']])

    def test_replay_attaches_missing_controls_without_duplicating(self):
        key = uuid.uuid4()
        self.upload([self.c1['id']], client_uuid=key)
        r = self.upload([self.c1['id'], self.c2['id']], client_uuid=key)
        self.assertEqual((Evidence.objects.count(), Evidence.objects.get().controls.count()), (1, 2))
        self.assertEqual(r.status_code, 200)

    def test_cannot_attach_to_a_control_of_another_dossier(self):
        self.as_user(self.e2)
        foreign = self.control('INC-01', self.other)
        self.as_user(self.e1)
        r = self.upload([foreign['id']])
        self.assertEqual(r.data['code'], 'control_other_site')
        self.assertEqual(Evidence.objects.count(), 0)

    def test_client_uuid_cannot_be_reused_by_someone_else(self):
        key = uuid.uuid4()
        self.upload([self.c1['id']], client_uuid=key)
        self.as_user(self.rev)
        r = self.upload([self.c1['id']], client_uuid=key)
        self.assertEqual((r.status_code, r.data['code']), (409, 'client_uuid_conflict'))

    def test_evidence_makes_a_control_documented(self):
        self.client.patch(f"/api/v1/inspection/controls/{self.c1['id']}/", {'version': 1, 'rating': 'SATISFACTORY', 'verification_mode': 'DIRECT_OBSERVATION', 'finding': 'OK'}, format='json')
        self.assertEqual(self.control('INC-01')['completeness']['status'], 'INCOMPLETE')
        self.upload([self.c1['id']])
        self.assertEqual(self.control('INC-01')['completeness']['status'], 'DOCUMENTED')


class FileValidationTests(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def test_content_sniffing_beats_extension_and_content_type(self):
        fake = SimpleUploadedFile('photo.jpg', b'<html>script</html>', content_type='image/jpeg')
        self.assertEqual(self.upload(f=fake).data['code'], 'invalid_file_type')
        exe = SimpleUploadedFile('x.exe', b'MZ\x90\x00', content_type='application/octet-stream')
        self.assertEqual(self.upload(f=exe).status_code, 400)

    def test_extension_must_match_content(self):
        png_named_pdf = SimpleUploadedFile('doc.pdf', jpeg().read(), content_type='application/pdf')
        self.assertEqual(self.upload(f=png_named_pdf).data['code'], 'extension_mismatch')

    def test_pdf_accepted(self):
        pdf = SimpleUploadedFile('rapport.pdf', b'%PDF-1.4\n%fake\n', content_type='application/pdf')
        r = self.upload(f=pdf, kind='MAINTENANCE_DECLARATION')
        self.assertEqual((r.status_code, r.data['mime'], r.data['is_image']), (201, 'application/pdf', False))

    def test_infected_file_rejected_and_not_stored(self):
        from apps.evidence.infrastructure.scanner import EICAR
        data = jpeg().read() + EICAR
        r = self.upload(f=SimpleUploadedFile('p.jpg', data, content_type='image/jpeg'))
        self.assertEqual((r.status_code, r.data['code']), (422, 'infected_file'))
        self.assertEqual(Evidence.objects.count(), 0)

    @override_settings(UPLOAD_MAX_BYTES=100)
    def test_size_limit_is_configurable(self):
        self.assertEqual(self.upload().status_code, 413)

    def test_upload_blocked_when_dossier_not_in_progress(self):
        self.client.post(f'/api/v1/mission-sites/{self.ms.pk}/transition/', {'target': 'SUBMITTED'}, format='json')
        self.assertEqual(self.upload().data['code'], 'site_locked')

    def test_stored_name_is_random_and_hides_original_name(self):
        r = self.upload(f=jpeg('Rapport confidentiel client.jpg'))
        ev = Evidence.objects.get(pk=r.data['id'])
        self.assertNotIn('confidentiel', ev.file.name)
        self.assertEqual(ev.original_name, 'Rapport confidentiel client.jpg')


class R02AttachmentAccessTests(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)
        self.ev = self.upload([self.control('INC-01')['id']], caption='x').data

    def test_assigned_engineer_downloads_file_and_thumbnail(self):
        r = self.client.get(f"/api/v1/evidence/{self.ev['id']}/file/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(b''.join(r.streaming_content).startswith(b'\xff\xd8\xff'))
        self.assertEqual(r['Cache-Control'], 'private, max-age=0, no-store')
        t = self.client.get(f"/api/v1/evidence/{self.ev['id']}/thumbnail/")
        self.assertEqual((t.status_code, t['Content-Type']), (200, 'image/jpeg'))

    def test_out_of_assignment_is_refused_attachment_included(self):
        for user in (self.e2, ):
            self.as_user(user)
            for suffix in ('', 'file/', 'thumbnail/'):
                self.assertEqual(self.client.get(f"/api/v1/evidence/{self.ev['id']}/{suffix}").status_code, 403, suffix)
            self.assertEqual(self.client.delete(f"/api/v1/evidence/{self.ev['id']}/").status_code, 403)
            self.assertEqual(self.client.get('/api/v1/evidence/', {'mission_site': str(self.ms.pk)}).status_code, 403)

    def test_manager_reads_but_unrelated_reviewer_cannot(self):
        self.as_user(self.rev)
        self.assertEqual(self.client.get(f"/api/v1/evidence/{self.ev['id']}/file/").status_code, 200)
        from apps.accounts.models import User
        from apps.common.roles import Role
        other_rev = User.objects.create_user('rev2@r.test', 'Mot-de-passe-solide-1', first_name='R', last_name='2', role=Role.REVIEWER)
        self.as_user(other_rev)
        self.assertEqual(self.client.get(f"/api/v1/evidence/{self.ev['id']}/file/").status_code, 403)

    def test_restricted_evidence_download_is_audited(self):
        self.client.patch(f"/api/v1/evidence/{self.ev['id']}/", {'is_restricted': True}, format='json')
        self.client.get(f"/api/v1/evidence/{self.ev['id']}/file/")
        self.assertTrue(AuditLog.objects.filter(action='DOWNLOAD_SENSITIVE', object_id=self.ev['id']).exists())

    def test_update_and_delete_by_author(self):
        r = self.client.patch(f"/api/v1/evidence/{self.ev['id']}/", {'caption': 'Nouvelle légende', 'kind': 'DOCUMENTED_TEST'}, format='json')
        self.assertEqual((r.data['caption'], r.data['kind']), ('Nouvelle légende', 'DOCUMENTED_TEST'))
        self.assertEqual(self.client.delete(f"/api/v1/evidence/{self.ev['id']}/").status_code, 204)
        self.assertEqual(Evidence.objects.count(), 0)
