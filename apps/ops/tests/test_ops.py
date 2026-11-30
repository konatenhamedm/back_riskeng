import io
import json
import os
import shutil
import tempfile
import uuid
import zipfile
from datetime import date

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase
from rest_framework.test import APITestCase

from apps.accounts.models import AuditLog, User
from apps.common.roles import Role
from apps.imports.infrastructure.models import LegacyIdMap
from apps.inspections.infrastructure.models import Control
from apps.inspections.tests.helpers import jpeg
from apps.ops.application import backup, reversibility
from apps.ops.application.pilot import build_pilot_workbook
from apps.ops.infrastructure import crypto
from apps.questionnaires.infrastructure.models import ActivityModule, Question, QuestionnaireVersion, Theme
from apps.directory.infrastructure.models import Site
from apps.reporting.tests.helpers import R, ReportBase

def has_pg() -> bool:
    """Évalué à l'exécution (jamais à l'import : la base de test n'existe pas encore). pg_dump doit avoir la même version majeure que le serveur."""
    return 'postgresql' in settings.DATABASES['default']['ENGINE'] and backup.tools_available()


PWD = 'Mot-de-passe-solide-1'


class CryptoTests(APITestCase):
    def test_round_trip_multi_chunk_and_wrong_key(self):
        from cryptography.fernet import Fernet
        key, other = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        d = tempfile.mkdtemp()
        try:
            src, enc, dec = (os.path.join(d, n) for n in ('a.bin', 'a.enc', 'a.out'))
            data = os.urandom(2_600_000)                                        # plus de 2 blocs de 1 Mo
            open(src, 'wb').write(data)
            crypto.encrypt_file(src, enc, key)
            self.assertNotIn(data[:64], open(enc, 'rb').read())                  # le fichier chiffré ne contient pas le clair
            crypto.decrypt_file(enc, dec, key)
            self.assertEqual(open(dec, 'rb').read(), data)
            with self.assertRaises(crypto.DecryptionError):
                crypto.decrypt_file(enc, dec, other)
            with self.assertRaises(crypto.DecryptionError):
                crypto.decrypt_file(src, dec, key)                               # pas un fichier chiffré
        finally:
            shutil.rmtree(d, ignore_errors=True)


class R08ImportTests(APITestCase):
    """R08 (1re moitié) — réimporter le même jeu pilote : effectifs identiques, aucun doublon."""

    def setUp(self):
        self.admin = User.objects.create_user('a@r.test', PWD, first_name='A', last_name='A', role=Role.ADMIN)
        r = self.client.post('/api/v1/auth/login/', {'email': 'a@r.test', 'password': PWD}, format='json')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, 'pilote.xlsx')
        self.meta = build_pilot_workbook(self.path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_import(self, kind):
        up = SimpleUploadedFile('pilote.xlsx', open(self.path, 'rb').read())
        job = self.client.post('/api/v1/imports/jobs/', {'file': up, 'kind': kind}, format='multipart')
        self.assertEqual(job.status_code, 201, job.data)
        applied = self.client.post(f"/api/v1/imports/jobs/{job.data['id']}/apply/", {}, format='json')
        self.assertEqual(applied.status_code, 200, applied.data)
        return job.data['stats'], applied.data['stats']

    def counts(self):
        return (Question.objects.count(), Theme.objects.count(), ActivityModule.objects.count(), Site.objects.count(), QuestionnaireVersion.objects.count(), LegacyIdMap.objects.count())

    def test_pilot_dataset_import_is_complete_and_idempotent(self):
        self.assertEqual((self.meta['questions'], self.meta['sites'], self.meta['control_lines']), (160, 5, 800))
        prev, applied = self.run_import('CATALOGUE')
        self.assertEqual((prev['to_create'], prev['errors'], prev['unchanged']), (160, 0, 0))
        self.assertEqual(prev['blank_ignored'], 14)                              # 12 emplacements préalloués + 1 ligne vide + l'exemple « # »
        self.assertEqual(applied['created'], 160)
        sp, sa = self.run_import('SITES')
        self.assertEqual((sp['to_create'], sa['created']), (5, 5))
        self.assertEqual(self.counts()[:3], (160, 8, 2))
        self.assertEqual(Site.objects.filter(name='Usine de transformation Nord').count(), 2)   # homonymes : deux établissements distincts
        before = self.counts()
        # relance du même fichier
        prev2, applied2 = self.run_import('CATALOGUE')
        sp2, _ = self.run_import('SITES')
        self.assertEqual((prev2['to_create'], prev2['to_update'], prev2['unchanged']), (0, 0, 160))
        self.assertEqual((sp2['to_create'], sp2['to_update'], sp2['unchanged']), (0, 0, 5))
        self.assertEqual(self.counts(), before)                                   # effectifs identiques, aucun doublon
        self.assertEqual(Site.objects.values('permanent_code').distinct().count(), 5)

    def test_pilot_catalogue_yields_800_control_lines_over_five_sites(self):
        from apps.directory.infrastructure.models import Organization
        from apps.missions.application.use_cases import AddSiteToMissionUseCase, CreateMissionUseCase, TransitionSiteUseCase
        from apps.questionnaires.application.use_cases import PublishVersionUseCase
        self.run_import('CATALOGUE')
        self.run_import('SITES')
        v = PublishVersionUseCase().execute(QuestionnaireVersion.objects.get())
        eng = User.objects.create_user('e@r.test', PWD, first_name='E', last_name='E', role=Role.ENGINEER)
        rev = User.objects.create_user('r@r.test', PWD, first_name='R', last_name='R', role=Role.REVIEWER)
        org = Organization.objects.create(name='Pilote')
        m = CreateMissionUseCase().execute(object='Pilote', mandant=org, insured=org, start_date=date(2027, 1, 15), end_date=date(2027, 3, 1), manager=rev)
        for s in Site.objects.all():
            ms = AddSiteToMissionUseCase().execute(m, site=s, engineer=eng, questionnaire_version=v, activity_modules=list(ActivityModule.objects.all()))
            TransitionSiteUseCase().execute(ms, target='IN_PROGRESS', actor=eng)
        self.assertEqual(Control.objects.count(), 800)                            # 5 sites × 160 contrôles


class ReversibilityTests(ReportBase):
    def test_export_contains_data_relations_identifiers_original_files_and_published_reports(self):
        rep = self.publish_site(self.ms, restricted_caption='Pièce restreinte')
        d = tempfile.mkdtemp()
        try:
            path = os.path.join(d, 'export.zip')
            m = reversibility.build_export(path)
            v = reversibility.verify_export(path)
            self.assertTrue(v['ok'], v['problems'])
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                self.assertTrue({'manifest.json', 'README.txt', 'relations.json'} <= names)
                self.assertIn('data/missions.mission.ndjson', names)
                self.assertIn('data/reporting.report.ndjson', names)
                self.assertIn('data/evidence.evidence.ndjson', names)
                rows = [json.loads(l) for l in zf.read('data/evidence.evidence.ndjson').decode().splitlines()]
                self.assertEqual(len(rows), m['counts']['evidence.evidence'])
                uuid.UUID(rows[0]['pk'])                                          # identifiants stables = UUID de l'application
                self.assertIn('mission_site', rows[0]['fields'])                  # clé étrangère exprimée par l'identifiant
                files = [n for n in names if n.startswith('files/private/')]
                self.assertTrue(any(n.endswith('.pdf') and '/reports/' in n for n in files))      # rapports publiés (PDF)
                self.assertTrue(any(n.endswith('.docx') for n in files))                          # et Word
                self.assertTrue(any('/evidence/' in n for n in files))                            # pièces originales
                site_id = str(self.ms.pk)
                ev_files = sorted(n for n in files if f'/evidence/{site_id}/' in n)
                self.assertEqual(len(ev_files), 2, ev_files)                                       # y compris la pièce à diffusion restreinte (le cabinet récupère TOUT)
                users = [json.loads(l) for l in zf.read('data/accounts.user.ndjson').decode().splitlines()]
                self.assertTrue(all(u['fields']['password'] == '' and u['fields']['mfa_secret'] == '' for u in users))   # aucun secret
                rels = json.loads(zf.read('relations.json'))
                self.assertTrue(any(r['model'] == 'actions.action' and r['field'] == 'controls' and r['type'] == 'many-to-many' and r['to'] == 'inspections.control' for r in rels))
                self.assertTrue(any(r['model'] == 'evidence.evidence' and r['field'] == 'mission_site' and r['to'] == 'missions.missionsite' for r in rels))
                snap = json.loads(zf.read('data/reporting.report.ndjson').decode().splitlines()[0])['fields']['snapshot']
                self.assertIn('capitals', snap)                                  # les données figées du rapport sont restituées
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_tampering_is_detected(self):
        self.publish_site(self.ms)
        d = tempfile.mkdtemp()
        try:
            path = os.path.join(d, 'e.zip')
            reversibility.build_export(path)
            bad = os.path.join(d, 'bad.zip')
            with zipfile.ZipFile(path) as zin, zipfile.ZipFile(bad, 'w') as zout:
                for i in zin.infolist():
                    data = zin.read(i.filename)
                    zout.writestr(i, data + b'x' if i.filename.endswith('.pdf') else data)
            v = reversibility.verify_export(bad)
            self.assertFalse(v['ok'])
            self.assertTrue(any('empreinte' in p for p in v['problems']))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_api_admin_only_audited_with_checksum(self):
        self.publish_site(self.ms)
        self.as_user(self.admin)
        r = self.client.post('/api/v1/ops/exports/')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data['counts']['missions.mission'], 1)
        dl = self.client.get(f"/api/v1/ops/exports/{r.data['id']}/download/")
        data = b''.join(dl.streaming_content)
        import hashlib
        self.assertEqual((dl.status_code, hashlib.sha256(data).hexdigest()), (200, r.data['sha256']))
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(data)))
        self.assertTrue(AuditLog.objects.filter(action='DOWNLOAD_SENSITIVE', after__export='reversibility').exists())
        for u in (self.rev, self.e1):
            self.as_user(u)
            self.assertEqual(self.client.post('/api/v1/ops/exports/').status_code, 403)
            self.assertEqual(self.client.get('/api/v1/ops/exports/').status_code, 403)


class HealthTests(APITestCase):
    def test_liveness_and_readiness(self):
        self.assertEqual(self.client.get('/api/health/').json(), {'status': 'ok'})
        r = self.client.get('/api/ready/')
        self.assertEqual((r.status_code, r.json()), (200, {'status': 'ok', 'database': 'ok', 'storage': 'ok'}))

    def test_api_root_lists_resources(self):
        r = self.client.get('/api/v1/').json()
        self.assertIn('login', r)
        self.assertIn('missions', r['resources'])


def _build_published_report():
    """Données committées (hors transaction de test) : pg_dump ne voit que ce qui est validé en base."""
    from apps.directory.infrastructure.models import Organization
    from apps.evidence.application.use_cases import UploadEvidenceUseCase
    from apps.missions.application.use_cases import AddSiteToMissionUseCase, CreateMissionUseCase, TransitionSiteUseCase
    from apps.questionnaires.application.use_cases import PublishVersionUseCase
    from apps.reporting.application import use_cases as ru
    rev = User.objects.create_user('rev@r.test', PWD, first_name='Awa', last_name='Rev', role=Role.REVIEWER, can_sign_technical_opinion=True)
    eng = User.objects.create_user('eng@r.test', PWD, first_name='Koffi', last_name='Eng', role=Role.ENGINEER)
    org = Organization.objects.create(name='Client')
    th = Theme.objects.create(code='INC', label='Incendie', order=1)
    v = QuestionnaireVersion.objects.create(name='Cat', version_no=1)
    Question.objects.create(version=v, code='INC-01', theme=th, label='Détection ?', order=1)
    PublishVersionUseCase().execute(v)
    m = CreateMissionUseCase().execute(object='M', mandant=org, insured=org, start_date=date(2027, 1, 15), end_date=date(2027, 3, 1), manager=rev)
    ms = AddSiteToMissionUseCase().execute(m, site=Site.objects.create(name='Site A', permanent_code='S-A'), engineer=eng)
    TransitionSiteUseCase().execute(ms, target='IN_PROGRESS', actor=eng)
    c = Control.objects.get(mission_site=ms)
    Control.objects.filter(pk=c.pk).update(rating='SATISFACTORY', verification_mode='DIRECT_OBSERVATION', finding='Conforme', assessed_on=date(2027, 1, 20), engineer=eng)
    UploadEvidenceUseCase().execute(actor=eng, ms=ms, upload=jpeg('p.jpg'), kind='DIRECT_OBSERVATION', caption='Centrale', controls=[Control.objects.get(pk=c.pk)])
    TransitionSiteUseCase().execute(ms, target='SUBMITTED', actor=eng)
    TransitionSiteUseCase().execute(ms, target='VALIDATED', actor=rev)
    r = ru.CreateReportUseCase().execute(actor=rev, kind='SITE', mission_site=ms, cutoff_date=date(2027, 2, 1))
    return ru.PublishReportUseCase().execute(r, actor=rev)


class R08BackupRestoreTests(TransactionTestCase):
    """R08 (2e moitié) — restaurer la sauvegarde sur un environnement isolé et ouvrir un rapport ainsi que ses preuves."""

    serialized_rollback = True      # restitue les données de migration (barème par défaut) après chaque nettoyage de base

    def setUp(self):
        if not has_pg():
            self.skipTest('PostgreSQL et pg_dump requis')
        self.tmp = tempfile.mkdtemp(prefix='rg-bk-')
        self.dbs = []
        self.report = _build_published_report()

    def tearDown(self):
        for name in self.dbs:
            try:
                backup.drop_database(name)
            except backup.OpsError:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def restore(self, src, key=None):
        name = f'test_restore_{uuid.uuid4().hex[:8]}'
        self.dbs.append(name)
        files = os.path.join(self.tmp, f'files-{name}')
        r = backup.restore_backup(src, target_db=name, files_dir=files, key=key)
        return name, files, r

    def test_backup_restore_and_verify_published_report_and_proofs(self):
        m = backup.create_backup(os.path.join(self.tmp, 'out'))
        self.assertEqual(m['tables']['reporting_report'], 1)
        self.assertEqual(m['tables']['evidence_evidence'], 1)
        name, files, r = self.restore(m['path'])
        v = backup.verify_restore(m['path'], target_db=name, files_dir=files)
        self.assertTrue(v['ok'], v['problems'])
        rep = v['checks']['report']
        self.assertEqual((rep['edition'], rep['files_ok'], rep['evidence_files']), (1, {'DOCX': True, 'PDF': True}, 1))   # rapport publié ouvert, preuve présente
        self.assertGreaterEqual(v['checks']['files'], 3)
        self.assertLess(r['duration_seconds'], 60)

    def test_incompatible_client_version_is_explained(self):
        from unittest import mock
        with mock.patch('apps.ops.application.backup.subprocess.run') as run:
            run.return_value.stdout = 'pg_dump (PostgreSQL) 9.6.1'
            with self.assertRaisesMessage(backup.OpsError, 'plus ancien que le serveur'):
                backup.check_tools()

    def test_newer_client_than_server_is_refused_because_the_dump_would_not_restore(self):
        from unittest import mock
        with mock.patch('apps.ops.application.backup.subprocess.run') as run, mock.patch.object(backup.connection, 'pg_version', 160013):
            run.return_value.stdout = 'pg_dump (PostgreSQL) 18.1'
            with self.assertRaisesMessage(backup.OpsError, 'plus récent que le serveur'):
                backup.check_tools()

    def test_pg_dump_version_formats(self):
        for out, major in (('pg_dump (PostgreSQL) 16.13 (Ubuntu 16.13-0ubuntu0.24.04.1)\n', 16), ('pg_dump (PostgreSQL) 18.4\n', 18),
                           ('pg_dump (PostgreSQL) 17.2 (Debian 17.2-1.pgdg120+1)', 17), ('pg_dump (PostgreSQL) 16.14 (Homebrew)', 16)):
            self.assertEqual(backup.parse_major(out), major, out)
        with self.assertRaises(backup.OpsError):
            backup.parse_major('n/a')

    def test_encrypted_backup_needs_the_key(self):
        from cryptography.fernet import Fernet
        key = Fernet.generate_key().decode()
        m = backup.create_backup(os.path.join(self.tmp, 'enc'), key=key)
        names = set(os.listdir(m['path']))
        self.assertEqual(names, {'db.dump.enc', 'files.tar.gz.enc', 'manifest.json'})          # plus aucun fichier en clair
        with self.assertRaises(backup.OpsError):
            self.restore(m['path'])                                                            # sans clé
        with self.assertRaises(crypto.DecryptionError):
            self.restore(m['path'], key=Fernet.generate_key().decode())                        # mauvaise clé
        name, files, _ = self.restore(m['path'], key=key)
        self.assertTrue(backup.verify_restore(m['path'], target_db=name, files_dir=files)['ok'])

    def test_corruption_and_unsafe_targets_are_refused(self):
        m = backup.create_backup(os.path.join(self.tmp, 'x'))
        with self.assertRaises(backup.OpsError):
            backup.restore_backup(m['path'], target_db=settings.DATABASES['default']['NAME'], files_dir=os.path.join(self.tmp, 'f'))    # jamais sur la base courante
        with self.assertRaises(backup.OpsError):
            backup.drop_database(settings.DATABASES['default']['NAME'])
        name, files, _ = self.restore(m['path'])
        # un fichier de preuve altéré après restauration est détecté
        victim = next(os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(files, 'private', 'evidence')) for f in fs)
        open(victim, 'ab').write(b'corrompu')
        v = backup.verify_restore(m['path'], target_db=name, files_dir=files)
        self.assertFalse(v['ok'])
        self.assertTrue(any('altéré' in p for p in v['problems']))
        # une sauvegarde altérée est refusée avant restauration
        with open(os.path.join(m['path'], 'db.dump'), 'ab') as fh:
            fh.write(b'x')
        with self.assertRaises(backup.OpsError):
            self.restore(m['path'])


class ProxyHostTests(APITestCase):
    def test_public_host_comes_from_the_proxy_header_when_enabled(self):
        """Derrière Apache le Host est 127.0.0.1:port ; l'hôte public arrive en X-Forwarded-Host."""
        from django.test import override_settings
        with override_settings(ALLOWED_HOSTS=['back.riskeng.site'], USE_X_FORWARDED_HOST=True):
            r = self.client.get('/api/health/', HTTP_HOST='127.0.0.1:8020', HTTP_X_FORWARDED_HOST='back.riskeng.site')
            self.assertEqual(r.status_code, 200)
        with override_settings(ALLOWED_HOSTS=['back.riskeng.site'], USE_X_FORWARDED_HOST=False):
            self.assertEqual(self.client.get('/api/health/', HTTP_HOST='127.0.0.1:8020', HTTP_X_FORWARDED_HOST='back.riskeng.site').status_code, 400)
