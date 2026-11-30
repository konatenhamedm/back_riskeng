import hashlib
import io
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.reporting.infrastructure.models import Report

from .helpers import R, ReportBase, docx_images, docx_text, pdf_images, pdf_text

SECRET = 'PHOTO CONFIDENTIELLE COFFRE'


class R07Tests(ReportBase):
    """R07 — publier trois sites sur cinq : synthèse partielle, photo restreinte absente des exports, clôture ultérieure sans effet."""

    def setUp(self):
        super().setUp()
        self.more_sites(3)                                     # 5 sites au total
        self.s = self.sites
        self.rep0 = self.publish_site(self.s[0], restricted_caption=SECRET)
        self.rep1 = self.publish_site(self.s[1])
        self.rep2 = self.publish_site(self.s[2])

    def group(self, **kw):
        self.as_user(self.rev)
        r = self.client.post(f'{R}/reports/', {'kind': 'GROUP', 'mission': str(self.mission.pk), 'cutoff_date': '2027-02-15', **kw}, format='json')
        assert r.status_code == 201, r.data
        return r.data

    def test_partial_synthesis_names_included_and_pending_sites_and_scopes_totals(self):
        self.as_user(self.rev)
        per = self.client.get(f'{R}/perimeter/', {'mission': str(self.mission.pk)}).data
        self.assertEqual((len(per['included']), len(per['pending']), per['is_partial'], per['can_generate']), (3, 2, True, True))
        g = self.group()
        self.assertTrue(g['is_partial'])
        self.assertEqual(sorted(g['summary']['pending']), sorted(per['pending']))
        self.assertEqual(sorted(g['summary']['included']), sorted(per['included']))
        docx, pdf = self.download(g['id'], 'docx'), self.download(g['id'], 'pdf')
        for txt, name in ((docx_text(docx), 'Word'), (pdf_text(pdf), 'PDF')):
            for site in per['included']:
                self.assertIn(site, txt, f'{name}: inclus {site}')
            for site in per['pending']:
                self.assertIn(site, txt, f'{name}: en attente {site}')
            self.assertIn('Synthèse partielle', txt) if name == 'Word' else self.assertIn('partielle', txt.lower())
            self.assertIn('615 000 000 FCFA', txt)               # 3 × 205 M : les totaux ne couvrent que les sites inclus
            self.assertIn('3 / 9', txt)                          # taux groupe : effectifs cumulés (3 sites × 1/3)
            self.assertIn('Édition 1', txt)                      # version du rapport de site retenue

    def test_restricted_photo_is_absent_from_site_and_group_exports(self):
        for rep in (self.rep0, self.rep1):
            pass
        d0, p0 = self.download(self.rep0['id'], 'docx'), self.download(self.rep0['id'], 'pdf')
        d1, p1 = self.download(self.rep1['id'], 'docx'), self.download(self.rep1['id'], 'pdf')
        self.assertNotIn(SECRET, docx_text(d0))
        self.assertNotIn(SECRET, pdf_text(p0))
        self.assertEqual(docx_images(d0), docx_images(d1))       # le site 0 a une photo de plus (restreinte) : elle n'est dans aucun des deux exports
        self.assertEqual(pdf_images(p0), pdf_images(p1))
        self.assertIn('1 pièce(s) à diffusion restreinte', docx_text(d0))   # on signale l'exclusion sans rien divulguer
        g = self.group()
        for fmt, txt in (('docx', docx_text), ('pdf', pdf_text)):
            self.assertNotIn(SECRET, txt(self.download(g['id'], fmt)))
        self.assertEqual(self.rep0['summary']['restricted_excluded'], 1)
        # la pièce restreinte reste consultable en interne pour son équipe
        self.as_user(self.e1)
        ev = self.client.get('/api/v1/evidence/', {'mission_site': str(self.s[0].pk)}).data
        self.assertEqual(sorted(e['is_restricted'] for e in ev), [False, True])

    def test_later_action_update_leaves_the_published_pdf_intact(self):
        sha = next(f['sha256'] for f in self.rep0['files'] if f['format'] == 'PDF')
        pdf_before = self.download(self.rep0['id'], 'pdf')
        snap_before = Report.objects.get(pk=self.rep0['id']).snapshot
        # clôture ultérieure de l'action du site 0 + changement de prix
        self.as_user(self.e1)
        proof = self.upload(ms=self.s[0]) if False else None
        self.as_user(self.rev)
        action = self.client.get('/api/v1/actions/', {'mission_site': str(self.s[0].pk)}).data['results'][0]
        ev = self.client.get('/api/v1/evidence/', {'mission_site': str(self.s[0].pk)}).data[0]
        c = self.client.post(f"/api/v1/actions/{action['id']}/close/", {'evidence': ev['id'], 'closed_on': '2027-03-10'}, format='json')
        self.assertEqual(c.status_code, 200, c.data)
        self.assertEqual(hashlib.sha256(self.download(self.rep0['id'], 'pdf')).hexdigest(), sha)       # PDF publié intact
        self.assertEqual(self.download(self.rep0['id'], 'pdf'), pdf_before)
        self.assertEqual(Report.objects.get(pk=self.rep0['id']).snapshot, snap_before)                 # données figées
        self.assertEqual(Report.objects.get(pk=self.rep0['id']).snapshot['actions'][0]['status'], 'OPEN')
        self.assertIn('Remplacer les extincteurs', pdf_text(pdf_before))

    def test_new_edition_is_numbered_supersedes_and_is_retained_by_the_synthesis(self):
        self.as_user(self.rev)
        action = self.client.get('/api/v1/actions/', {'mission_site': str(self.s[0].pk)}).data['results'][0]
        ev = self.client.get('/api/v1/evidence/', {'mission_site': str(self.s[0].pk)}).data[0]
        self.client.post(f"/api/v1/actions/{action['id']}/close/", {'evidence': ev['id'], 'closed_on': '2027-03-10'}, format='json')
        d2 = self.new_report(self.s[0], self.rev, cutoff_date='2027-03-31')
        self.assertIsNone(d2['version_no'])
        p2 = self.publish(d2['id']).data
        self.assertEqual((p2['version_no'], p2['status']), (2, 'PUBLISHED'))
        self.assertEqual(Report.objects.get(pk=self.rep0['id']).status, 'SUPERSEDED')
        t2 = docx_text(self.download(p2['id'], 'docx'))
        self.assertIn('Édition 2', t2)
        self.assertIn('Clôturée', t2)                                    # la nouvelle édition distingue la clôture postérieure à la visite
        self.assertIn('après la visite', t2)
        g = self.group()
        retained = {x['site_name']: x['retained_version'] for x in g['report_sites'] if x['state'] == 'INCLUDED'}
        self.assertEqual(retained[self.s[0].site.name], 2)
        self.assertEqual(retained[self.s[1].site.name], 1)               # versions retenues par site
        # numérotation indépendante par site
        self.assertEqual(self.client.get(f"{R}/reports/{self.rep1['id']}/").data['version_no'], 1)
        # l'édition 1 reste téléchargeable, intacte
        self.assertEqual(hashlib.sha256(self.download(self.rep0['id'], 'pdf')).hexdigest(), next(f['sha256'] for f in self.rep0['files'] if f['format'] == 'PDF'))

    def test_definitive_synthesis_covers_the_whole_perimeter_and_is_versioned(self):
        for ms in self.s[3:]:
            self.publish_site(ms)
        g = self.group()
        self.assertFalse(g['is_partial'])
        self.assertEqual(g['summary']['pending'], [])
        txt = docx_text(self.download(g['id'], 'docx'))
        self.assertIn('Synthèse définitive', txt)
        self.assertIn('1 025 000 000 FCFA', txt)                          # 5 × 205 M
        self.assertIn('5 / 15', txt)
        p = self.publish(g['id']).data
        self.assertEqual((p['status'], p['version_no'], p['is_partial']), ('PUBLISHED', 1, False))
        self.assertEqual({f['format'] for f in p['files']}, {'DOCX', 'PDF'})
        g2 = self.group()
        p2 = self.publish(g2['id']).data
        self.assertEqual(p2['version_no'], 2)
        self.assertEqual(Report.objects.get(pk=p['id']).status, 'SUPERSEDED')
        self.assertEqual(self.client.patch(f"{R}/reports/{p['id']}/", {'title': 'x'}, format='json').data['code'], 'report_published')

    def test_partial_synthesis_can_be_published_and_says_so(self):
        g = self.group()
        p = self.publish(g['id']).data
        self.assertTrue(p['is_partial'])
        self.assertIn('partielle', pdf_text(self.download(p['id'], 'pdf')).lower())
        self.assertEqual(sorted(x['state'] for x in p['report_sites']), ['INCLUDED'] * 3 + ['PENDING'] * 2)

    def test_group_report_permissions(self):
        self.as_user(self.e1)
        self.assertEqual(self.client.post(f'{R}/reports/', {'kind': 'GROUP', 'mission': str(self.mission.pk)}, format='json').status_code, 403)
        g = self.group()
        self.as_user(self.e1)
        self.assertEqual(self.client.get(f"{R}/reports/{g['id']}/").status_code, 403)
        self.assertEqual(self.client.get(f'{R}/perimeter/', {'mission': str(self.mission.pk)}).status_code, 403)
        self.as_user(self.admin)
        self.assertEqual(self.client.get(f"{R}/reports/{g['id']}/").status_code, 200)
        self.assertEqual(self.client.post(f"{R}/reports/{g['id']}/publish/").status_code, 403)
        listing = self.client.get(f'{R}/reports/', {'kind': 'GROUP'}).data
        self.assertEqual(listing['count'], 1)

    def test_synthesis_needs_at_least_one_published_site(self):
        from datetime import date
        from apps.directory.infrastructure.models import Organization
        from apps.missions.application.use_cases import AddSiteToMissionUseCase, CreateMissionUseCase
        from apps.directory.infrastructure.models import Site
        org = Organization.objects.create(name='Autre client')
        m2 = CreateMissionUseCase().execute(object='M2', mandant=org, insured=org, start_date=date(2027, 5, 1), end_date=date(2027, 6, 1), manager=self.rev)
        AddSiteToMissionUseCase().execute(m2, site=Site.objects.create(name='Z', permanent_code='S-Z'))
        self.as_user(self.rev)
        self.assertFalse(self.client.get(f'{R}/perimeter/', {'mission': str(m2.pk)}).data['can_generate'])
        g = self.client.post(f'{R}/reports/', {'kind': 'GROUP', 'mission': str(m2.pk)}, format='json').data
        self.assertEqual(self.publish(g['id']).data['code'], 'no_published_site')


class DepositTests(ReportBase):
    def test_hand_edited_word_is_traced_only_when_deposited(self):
        rep = self.publish_site(self.ms)
        self.as_user(self.rev)
        url = f"{R}/reports/{rep['id']}/deposit/"
        self.assertEqual(self.client.post(url, {'file': SimpleUploadedFile('x.docx', b'pas un docx')}, format='multipart').data['code'], 'invalid_docx')
        self.assertEqual(self.client.post(url, {'file': SimpleUploadedFile('x.pdf', b'%PDF')}, format='multipart').status_code, 400)
        original = self.download(rep['id'], 'docx')
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(original)) as zin, zipfile.ZipFile(buf, 'w') as zout:      # Word modifié à la main : un octet de plus dans le document
            for item in zin.infolist():
                data = zin.read(item.filename)
                zout.writestr(item, data + (b' ' if item.filename == 'word/document.xml' else b''))
        r = self.client.post(url, {'file': SimpleUploadedFile('modifie.docx', buf.getvalue()), 'note': 'Mise en forme finale par M. Diallo'}, format='multipart')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data['sha256'], hashlib.sha256(buf.getvalue()).hexdigest())
        got = self.client.get(f"{R}/reports/{rep['id']}/").data
        self.assertEqual({f['format'] for f in got['files']}, {'DOCX', 'PDF', 'DOCX_RETURNED'})
        self.assertEqual(self.download(rep['id'], 'docx_returned'), buf.getvalue())
        self.assertEqual(self.download(rep['id'], 'docx'), original)                                # l'original publié n'est jamais remplacé
        self.as_user(self.e1)
        self.assertEqual(self.client.post(url, {'file': SimpleUploadedFile('m.docx', buf.getvalue())}, format='multipart').status_code, 403)

    def test_cannot_deposit_on_a_draft(self):
        self.fill(self.ms)
        draft = self.new_report(self.ms, self.rev)
        self.assertEqual(self.client.post(f"{R}/reports/{draft['id']}/deposit/", {'file': SimpleUploadedFile('m.docx', b'x')}, format='multipart').data['code'], 'report_not_published')

    def test_downloads_are_audited(self):
        from apps.accounts.models import AuditLog
        rep = self.publish_site(self.ms)
        self.download(rep['id'], 'pdf')
        self.assertTrue(AuditLog.objects.filter(action='DOWNLOAD_SENSITIVE', object_id=rep['id']).exists())
