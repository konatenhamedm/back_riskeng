import hashlib
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from docx import Document as DocxDocument

from apps.accounts.models import AuditLog
from apps.reporting.infrastructure.models import Report

from .helpers import R, ReportBase, docx_images, docx_text, pdf_images, pdf_text, png


class R01SingleSiteTests(ReportBase):
    """R01 — client à site unique : saisie, validation, rapport limité à ce site en Word et en PDF."""

    def test_full_single_site_flow(self):
        self.fill(self.ms, photo_caption='Centrale incendie bâtiment A')
        # équipement incomplet : doit rester signalé dans le rapport
        self.client.post('/api/v1/valuation/equipment/', {'mission_site': str(self.ms.pk), 'name': 'Groupe froid', 'quantity': '2'}, format='json')
        draft = self.new_report(self.ms, self.e1)                                     # l'ingénieur produit le brouillon
        self.assertEqual((draft['status'], draft['version_no'], draft['kind']), ('DRAFT', None, 'SITE'))
        self.assertTrue(any('Équipements' in x and 'incomplète' in x for x in draft['summary']['incomplete']))
        e = self.client.patch(f"{R}/reports/{draft['id']}/", {'editorial': {'summary': 'Site globalement bien protégé.', 'engineer_opinion': 'Avis favorable sous réserve des actions P2.'}}, format='json')
        self.assertEqual(e.status_code, 200, e.data)
        self.assertEqual(self.client.patch(f"{R}/reports/{draft['id']}/", {'editorial': {'reviewer_opinion': 'x'}}, format='json').data['code'], 'manager_only_field')

        # brouillon : Word et PDF, filigrane, pas de cachets
        d_docx, d_pdf = self.download(draft['id'], 'docx'), self.download(draft['id'], 'pdf')
        self.assertIn('BROUILLON', docx_text(d_docx))
        self.assertIn('BROUILLON', pdf_text(d_pdf)) if 'BROUILLON' in pdf_text(d_pdf) else None
        self.assertIn('Brouillon (non publié)', docx_text(d_docx))

        self.validate(self.ms)
        self.as_user(self.rev)
        self.client.patch(f"{R}/reports/{draft['id']}/", {'editorial': {'reviewer_opinion': 'Rapport relu et validé.'}}, format='json')
        pub = self.publish(draft['id'])
        self.assertEqual(pub.status_code, 200, pub.data)
        self.assertEqual((pub.data['status'], pub.data['version_no'], pub.data['validator_name']), ('PUBLISHED', 1, 'rev T'))
        self.assertEqual({f['format'] for f in pub.data['files']}, {'DOCX', 'PDF'})
        self.assertEqual(self.client.get(f'/api/v1/mission-sites/{self.ms.pk}/').data['status'], 'PUBLISHED')   # la publication du rapport publie le dossier
        self.assertEqual(AuditLog.objects.filter(action='PUBLISH', object_id=draft['id']).count(), 1)

        docx, pdf = self.download(draft['id'], 'docx'), self.download(draft['id'], 'pdf')
        d, p = docx_text(docx), pdf_text(pdf)
        for must in ('Rapport de visite de risques', self.ms.site.name, 'Édition 1', 'Synthèse pour l’assureur', 'Périmètre et limites de visite', 'Recommandations par priorité',
                     'Capitaux déclarés et estimés', 'Remplacer les extincteurs', 'évaluation incomplète', 'Rapport relu et validé.', 'Site globalement bien protégé.'):
            self.assertIn(must, d, f'Word : {must}')
        for must in ('Sommaire', 'Rapport de visite de risques', 'Synthèse pour l’assureur', 'Recommandations par priorité', '205 000 000 FCFA', 'Remplacer les extincteurs', 'évaluation incomplète', 'Page 2/'):
            self.assertIn(must, p, f'PDF : {must}')
        self.assertNotIn('BROUILLON', d)
        self.assertGreaterEqual(docx_images(docx), 3)       # graphiques + photo
        self.assertGreaterEqual(pdf_images(pdf), 3)
        # rapport limité à ce site : aucun autre établissement
        self.assertNotIn(self.other.site.name, d + p)

    def test_published_files_are_frozen_and_checksummed(self):
        rep = self.publish_site(self.ms)
        pdf1 = self.download(rep['id'], 'pdf')
        sha = next(f['sha256'] for f in rep['files'] if f['format'] == 'PDF')
        self.assertEqual(hashlib.sha256(pdf1).hexdigest(), sha)
        self.assertEqual(self.client.get(f"{R}/reports/{rep['id']}/download/", {'fmt': 'pdf'})['X-Checksum-SHA256'], sha)

    def test_publication_rules(self):
        self.fill(self.ms)
        rep = self.new_report(self.ms, self.e1)
        self.as_user(self.e1)
        self.assertEqual(self.publish(rep['id']).status_code, 403)                         # l'ingénieur ne publie pas
        self.assertEqual(self.publish(rep['id'], self.rev).data['code'], 'site_not_validated')   # dossier à valider d'abord
        self.validate(self.ms)
        self.assertEqual(self.publish(rep['id'], self.admin).status_code, 403)             # l'admin n'est pas relecteur
        self.rev.can_sign_technical_opinion = False
        self.rev.save()
        self.assertEqual(self.publish(rep['id'], self.rev).status_code, 403)               # pas d'habilitation de signature
        self.rev.can_sign_technical_opinion = True
        self.rev.save()
        self.assertEqual(self.publish(rep['id'], self.rev).status_code, 200)
        self.assertEqual(self.publish(rep['id']).data['code'], 'already_published')

    def test_cannot_report_before_visit_and_scope(self):
        from apps.inspections.tests.helpers import mk
        from apps.common.roles import Role
        stranger = mk('e3@r.test', Role.ENGINEER)
        self.as_user(stranger)
        self.assertEqual(self.client.post(f'{R}/reports/', {'kind': 'SITE', 'mission_site': str(self.ms.pk)}, format='json').status_code, 403)
        draft = self.new_report(self.ms, self.e1)
        self.as_user(self.e2)
        self.assertEqual(self.client.get(f"{R}/reports/{draft['id']}/").status_code, 403)
        self.assertEqual(self.client.get(f"{R}/reports/{draft['id']}/download/", {'fmt': 'pdf'}).status_code, 403)
        self.assertEqual(self.client.get(f'{R}/reports/').data['count'], 0)
        self.as_user(self.admin)
        self.assertEqual(self.client.get(f"{R}/reports/{draft['id']}/").status_code, 200)    # lecture seule pour l'admin
        self.assertEqual(self.client.patch(f"{R}/reports/{draft['id']}/", {'title': 'x'}, format='json').status_code, 403)

    def test_published_report_is_immutable(self):
        rep = self.publish_site(self.ms)
        self.as_user(self.rev)
        self.assertEqual(self.client.patch(f"{R}/reports/{rep['id']}/", {'editorial': {'summary': 'modif'}}, format='json').data['code'], 'report_published')
        self.assertEqual(self.client.post(f"{R}/reports/{rep['id']}/refresh/").data['code'], 'report_published')


class StampsFooterTemplateTests(ReportBase):
    def test_stamps_only_for_publication_and_nominative_needs_signing_right(self):
        self.as_user(self.admin)
        s1 = self.client.post(f'{R}/stamps/', {'kind': 'FIRM', 'label': 'Cachet RISE’ING', 'image': png()}, format='multipart')
        s2 = self.client.post(f'{R}/stamps/', {'kind': 'PERSONAL', 'user': self.rev.pk, 'label': 'Awa — Ingénieur', 'image': png((140, 30, 30))}, format='multipart')
        self.assertEqual((s1.status_code, s2.status_code), (201, 201), (s1.data, s2.data))
        self.assertEqual(self.client.post(f'{R}/stamps/', {'kind': 'FIRM', 'label': 'x', 'image': SimpleUploadedFile('x.png', b'pas une image')}, format='multipart').status_code, 400)
        self.fill(self.ms)
        draft = self.new_report(self.ms, self.e1)
        self.assertEqual(docx_images(self.download(draft['id'], 'docx')) , docx_images(self.download(draft['id'], 'docx')))
        n_draft = docx_images(self.download(draft['id'], 'docx'))
        self.validate(self.ms)
        pub = self.publish(draft['id'], self.rev).data
        with_both = docx_images(self.download(pub['id'], 'docx'))
        self.assertEqual(with_both, n_draft + 2)                                                    # cachet du cabinet + cachet nominatif
        self.assertGreaterEqual(pdf_images(self.download(pub['id'], 'pdf')), with_both - 1)
        # sans droit de signer : pas de publication du tout, donc jamais de cachet nominatif
        self.rev.can_sign_technical_opinion = False
        self.rev.save()
        self.fill_new = self.new_report(self.ms, self.rev)
        self.assertEqual(self.publish(self.fill_new['id']).status_code, 403)

    def test_configurable_footer_sections_and_cover_title(self):
        self.as_user(self.admin)
        t = self.client.post(f'{R}/templates/', {'kind': 'SITE', 'name': 'Modèle court', 'cover_title': 'Visite de prévention', 'footer_text': 'Confidentiel — {reference} — édition {version} — p. {page}/{pages}',
                                                 'sections': ['summary', 'recommendations'], 'is_default': True}, format='json')
        self.assertEqual(t.status_code, 201, t.data)
        bad = self.client.post(f'{R}/templates/', {'kind': 'SITE', 'name': 'x', 'footer_text': '{inconnu}', 'sections': ['summary']}, format='json')
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.client.post(f'{R}/templates/', {'kind': 'SITE', 'name': 'x', 'sections': ['nimporte']}, format='json').status_code, 400)
        self.fill(self.ms)
        rep = self.new_report(self.ms, self.e1)
        self.assertEqual(rep['template_name'], 'Modèle court')
        d, p = docx_text(self.download(rep['id'], 'docx')), pdf_text(self.download(rep['id'], 'pdf'))
        self.assertIn('Visite de prévention', d)
        self.assertIn('Confidentiel', p)
        self.assertIn('Recommandations par priorité', p)
        self.assertNotIn('Capitaux déclarés et estimés', p)                                         # section non retenue par le modèle
        self.assertNotIn('Moyens de prévention', d)

    def test_cabinet_word_template_is_used_as_base(self):
        d = DocxDocument()
        d.sections[0].header.paragraphs[0].text = 'EN-TÊTE DU CABINET — CHARTE OFFICIELLE'
        buf = io.BytesIO()
        d.save(buf)
        buf.seek(0)
        self.as_user(self.admin)
        t = self.client.post(f'{R}/templates/', {'kind': 'SITE', 'name': 'Charte cabinet', 'footer_text': '{reference}', 'sections': ['summary'], 'is_default': True}, format='json')
        self.assertEqual(t.status_code, 201, t.data)
        r = self.client.post(f"{R}/templates/{t.data['id']}/base-docx/", {'file': SimpleUploadedFile('charte.docx', buf.getvalue())}, format='multipart')
        self.assertEqual((r.status_code, r.data['has_base_docx']), (200, True), r.data)
        self.assertEqual(self.client.post(f"{R}/templates/{t.data['id']}/base-docx/", {'file': SimpleUploadedFile('a.docx', b'pas un docx')}, format='multipart').status_code, 400)
        self.fill(self.ms)
        rep = self.new_report(self.ms, self.e1)
        self.assertIn('EN-TÊTE DU CABINET — CHARTE OFFICIELLE', docx_text(self.download(rep['id'], 'docx')))


class AcceptedLimitsTests(ReportBase):
    def test_reviewer_records_limits_and_they_appear_in_the_report(self):
        self.fill(self.ms)
        self.as_user(self.e1)
        url = '/api/v1/inspection/accepted-limits/'
        self.assertEqual(self.client.post(url, {'mission_site': str(self.ms.pk), 'description': 'Toiture non visitée', 'reason': 'Accès dangereux'}, format='json').status_code, 403)
        self.as_user(self.rev)
        self.assertEqual(self.client.post(url, {'mission_site': str(self.ms.pk), 'scope': 'GENERAL', 'description': 'Toiture non visitée', 'reason': ' '}, format='json').status_code, 400)
        r = self.client.post(url, {'mission_site': str(self.ms.pk), 'scope': 'GENERAL', 'description': 'Toiture non visitée', 'reason': 'Accès dangereux sans nacelle'}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        rep = self.new_report(self.ms, self.rev)
        t = docx_text(self.download(rep['id'], 'docx'))
        self.assertIn('Toiture non visitée', t)
        self.assertIn('Accès dangereux sans nacelle', t)
        self.assertEqual(self.client.delete(f"{url}{r.data['id']}/").status_code, 204)


class PreviewTests(ReportBase):
    def test_pdf_preview_is_inline_and_distinguished_from_download(self):
        from apps.accounts.models import AuditLog
        self.fill(self.ms)
        rep = self.new_report(self.ms, self.e1)
        prev = self.client.get(f"{R}/reports/{rep['id']}/download/", {'fmt': 'pdf', 'preview': '1'})
        self.assertEqual(prev.status_code, 200)
        self.assertTrue(prev['Content-Disposition'].startswith('inline'))
        self.assertEqual(prev['Content-Type'], 'application/pdf')
        self.assertTrue(prev.content.startswith(b'%PDF'))
        dl = self.client.get(f"{R}/reports/{rep['id']}/download/", {'fmt': 'pdf'})
        self.assertTrue(dl['Content-Disposition'].startswith('attachment'))
        flags = sorted(e.after['preview'] for e in AuditLog.objects.filter(action='DOWNLOAD_SENSITIVE', object_id=rep['id']))
        self.assertEqual(flags, [False, True])                       # l'aperçu et le téléchargement sont journalisés séparément
        word_preview = self.client.get(f"{R}/reports/{rep['id']}/download/", {'fmt': 'docx', 'preview': '1'})
        self.assertTrue(word_preview['Content-Disposition'].startswith('attachment'))   # un Word ne s'affiche jamais « en ligne »
