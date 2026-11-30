from io import BytesIO

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.common.roles import Role
from apps.directory.infrastructure.models import Site
from apps.imports.infrastructure.models import LegacyIdMap
from apps.questionnaires.infrastructure.models import ActivityModule, Question, QuestionnaireVersion, Theme, VersionStatus

PWD = 'Mot-de-passe-solide-1'
HEAD = ['Code', 'Thème', 'Activité', 'Question', 'Consigne', 'Vérification attendue', 'Mode de vérification']


def workbook(rows, sheet='Checklist', head=HEAD, title=True) -> SimpleUploadedFile:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    if title:
        ws.append(['RISE’ING — Checklist terrain GNA 2027'])
        ws.append([])
    ws.append(head)
    for r in rows:
        ws.append(r)
    buf = BytesIO()
    wb.save(buf)
    return SimpleUploadedFile('classeur.xlsx', buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


GOOD = [
    ['INC-01', 'Incendie', '', 'Détection incendie présente ?', 'Vérifier les centrales', 'Plan de maintenance', 'Observation directe ; Essai'],
    ['INC-02', 'Incendie', '', 'Extincteurs contrôlés ?', '', 'Étiquettes de contrôle', "Déclaration d'entretien"],
    ['FRO-01', 'Froid', 'Chaîne du froid', 'Températures enregistrées ?', '', '', 'Essai documenté'],
    ['INC-03', None, None, None, None, None, None],            # ligne vierge préallouée (code seul)
    [None] * 7,                                                  # ligne totalement vide
]


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user('a@r.test', PWD, first_name='A', last_name='A', role=Role.ADMIN)
        self.eng = User.objects.create_user('e@r.test', PWD, first_name='E', last_name='E', role=Role.ENGINEER)
        self.login(self.admin)

    def login(self, u):
        r = self.client.post('/api/v1/auth/login/', {'email': u.email, 'password': PWD}, format='json')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")

    def preview(self, f, kind='CATALOGUE'):
        return self.client.post('/api/v1/imports/jobs/', {'file': f, 'kind': kind}, format='multipart')

    def apply(self, job_id, **body):
        return self.client.post(f'/api/v1/imports/jobs/{job_id}/apply/', body, format='json')


class CatalogueImportTests(Base):
    def test_preview_writes_nothing_and_reports_stats(self):
        r = self.preview(workbook(GOOD))
        self.assertEqual(r.status_code, 201, r.data)
        st = r.data['stats']
        self.assertEqual((st['to_create'], st['blank_ignored'], st['errors'], st['rows_read']), (3, 2, 0, 3))
        self.assertEqual(Question.objects.count() + Theme.objects.count() + QuestionnaireVersion.objects.count(), 0)

    def test_apply_creates_draft_version_with_themes_modules_modes(self):
        job = self.preview(workbook(GOOD)).data
        r = self.apply(job['id'])
        self.assertEqual(r.status_code, 200, r.data)
        v = QuestionnaireVersion.objects.get()
        self.assertEqual(v.status, VersionStatus.DRAFT)
        self.assertEqual(v.questions.count(), 3)
        self.assertEqual({t.label for t in Theme.objects.all()}, {'Incendie', 'Froid'})
        self.assertEqual(ActivityModule.objects.get().label, 'Chaîne du froid')
        q1 = v.questions.get(code='INC-01')
        self.assertEqual(q1.allowed_modes, ['DIRECT_OBSERVATION', 'DOCUMENTED_TEST'])
        self.assertIsNone(q1.module)
        self.assertFalse(v.questions.filter(code='INC-03').exists())  # emplacement vide non importé
        self.assertEqual(self.apply(job['id']).status_code, 409)       # un aperçu ne s'applique qu'une fois

    def test_errors_name_sheet_row_and_field_and_block_apply(self):
        rows = GOOD[:3] + [['INC-02', 'Incendie', '', 'Doublon de code', '', '', ''],
                           ['ELE-01', '', '', 'Thème manquant', '', '', ''],
                           ['ELE-02', 'Électricité', '', 'Mode bizarre', '', '', 'Télépathie']]
        job = self.preview(workbook(rows)).data
        errs = {(e['row'], e['field']): e for e in job['errors']}
        self.assertEqual(job['stats']['errors'], 2)
        # lignes Excel réelles : titre(1), vide(2), en-têtes(3), INC-01(4), INC-02(5), FRO-01(6), doublon(7), sans thème(8), mode inconnu(9)
        self.assertEqual(errs[(7, 'code')]['sheet'], 'Checklist')
        self.assertIn('ligne 5', errs[(7, 'code')]['message'])
        self.assertIn((8, 'theme'), errs)
        fields = {e['field'] for e in job['errors'] if e['level'] == 'error'}
        self.assertEqual(fields, {'code', 'theme'})
        self.assertTrue(any(e['level'] == 'warning' and e['field'] == 'modes' for e in job['errors']))
        self.assertEqual(self.apply(job['id']).data['code'], 'import_has_errors')
        ok = self.apply(job['id'], skip_errors=True)
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(Question.objects.count(), 4)  # 3 valides + ELE-02 ; doublon et ligne sans thème écartés

    def test_rerun_same_file_creates_no_duplicates(self):
        j1 = self.preview(workbook(GOOD)).data
        self.apply(j1['id'])
        counts = (Question.objects.count(), Theme.objects.count(), ActivityModule.objects.count(), QuestionnaireVersion.objects.count(), LegacyIdMap.objects.count())
        j2 = self.preview(workbook(GOOD)).data
        self.assertEqual((j2['stats']['to_create'], j2['stats']['to_update'], j2['stats']['unchanged']), (0, 0, 3))
        self.apply(j2['id'])
        self.assertEqual(counts, (Question.objects.count(), Theme.objects.count(), ActivityModule.objects.count(), QuestionnaireVersion.objects.count(), LegacyIdMap.objects.count()))

    def test_changed_row_is_updated_not_duplicated(self):
        self.apply(self.preview(workbook(GOOD)).data['id'])
        changed = [list(r) for r in GOOD]
        changed[1][3] = 'Extincteurs contrôlés et étiquetés ?'
        j = self.preview(workbook(changed)).data
        self.assertEqual((j['stats']['to_update'], j['stats']['unchanged']), (1, 2))
        self.apply(j['id'])
        self.assertEqual(Question.objects.count(), 3)
        self.assertEqual(Question.objects.get(code='INC-02').label, 'Extincteurs contrôlés et étiquetés ?')

    def test_published_version_blocks_changes(self):
        self.apply(self.preview(workbook(GOOD)).data['id'])
        QuestionnaireVersion.objects.update(status=VersionStatus.PUBLISHED)
        changed = [list(r) for r in GOOD]
        changed[0][3] = 'Autre libellé'
        r = self.apply(self.preview(workbook(changed)).data['id'])
        self.assertEqual((r.status_code, r.data['code']), (409, 'version_locked'))

    def test_header_aliases_without_accents_and_missing_sheet(self):
        f = workbook([['X-1', 'Sécurité', '', 'Question ?']], head=['ref', 'categorie', 'module', 'controle'], title=False)
        self.assertEqual(self.preview(f).data['stats']['to_create'], 1)
        bad = self.preview(workbook(GOOD, sheet='Autre'))
        self.assertEqual(bad.data['stats']['errors'], 1)
        self.assertIn('Checklist', bad.data['errors'][0]['message'])

    def test_rejects_non_xlsx_and_non_admin(self):
        r = self.preview(SimpleUploadedFile('x.csv', b'a,b', content_type='text/csv'))
        self.assertEqual(r.status_code, 400)
        r = self.preview(SimpleUploadedFile('x.xlsx', b'pas un zip', content_type='application/octet-stream'))
        self.assertEqual(r.status_code, 400)
        self.login(self.eng)
        self.assertEqual(self.preview(workbook(GOOD)).status_code, 403)
        self.assertEqual(self.client.get('/api/v1/imports/jobs/').status_code, 403)


class SitesImportTests(Base):
    HEAD = ['Code', 'Site', 'Adresse', 'Ville', 'Activité', 'Société exploitante']
    ROWS = [['S1', 'Usine Nord', 'Zone 4', 'Abidjan', 'Huilerie', 'YESHI Industries'],
            ['S2', 'Usine Nord', 'Zone 5', 'Bouaké', 'Huilerie', 'YESHI Industries'],   # même nom : établissement distinct
            ['S3', None, None, None, None, None]]

    def f(self, rows=None):
        return workbook(rows or self.ROWS, sheet='Sites', head=self.HEAD)

    def test_homonyms_stay_distinct_and_rerun_is_idempotent(self):
        j = self.preview(self.f(), 'SITES').data
        self.assertEqual((j['stats']['to_create'], j['stats']['blank_ignored']), (2, 1))
        self.apply(j['id'])
        self.assertEqual(Site.objects.filter(name='Usine Nord').count(), 2)
        self.assertEqual(Site.objects.get(city='Bouaké').operating_company.name, 'YESHI Industries')
        codes = set(Site.objects.values_list('permanent_code', flat=True))
        j2 = self.preview(self.f(), 'SITES').data
        self.assertEqual(j2['stats']['unchanged'], 2)
        self.apply(j2['id'])
        self.assertEqual(Site.objects.count(), 2)
        self.assertEqual(codes, set(Site.objects.values_list('permanent_code', flat=True)))  # codes permanents inchangés

    def test_update_on_changed_address(self):
        self.apply(self.preview(self.f(), 'SITES').data['id'])
        rows = [list(r) for r in self.ROWS]
        rows[0][2] = 'Zone industrielle 9'
        j = self.preview(self.f(rows), 'SITES').data
        self.assertEqual((j['stats']['to_update'], j['stats']['unchanged']), (1, 1))
        self.apply(j['id'])
        self.assertEqual(Site.objects.count(), 2)
        self.assertEqual(Site.objects.get(city='Abidjan').address, 'Zone industrielle 9')


class TemplateTests(Base):
    def download(self, **q):
        return self.client.get('/api/v1/imports/template/', q)

    def test_every_profile_can_download_the_template(self):
        for u in (self.admin, self.eng):
            self.login(u)
            r = self.download()
            self.assertEqual(r.status_code, 200)
            self.assertIn('spreadsheetml', r['Content-Type'])
            self.assertIn('RISEING_Modele_Classeur_v', r['Content-Disposition'])
        self.client.credentials()
        self.assertEqual(self.download().status_code, 401)

    def test_template_structure(self):
        from openpyxl import load_workbook
        wb = load_workbook(BytesIO(self.download().content))
        self.assertEqual(wb.sheetnames, ['LISEZ-MOI', 'Checklist', 'Sites', 'Listes'])
        self.assertEqual([c.value for c in wb['Checklist'][1]][:4], ['Code *', 'Thème *', 'Module d’activité', 'Question *'])
        self.assertEqual(wb.sheetnames[1:3], ['Checklist', 'Sites'])
        only = load_workbook(BytesIO(self.download(kind='SITES').content))
        self.assertNotIn('Checklist', only.sheetnames)

    def _filled(self, kind, sheet, rows):
        """Un modèle rempli par un utilisateur (exemples conservés) doit s'importer sans erreur."""
        from openpyxl import load_workbook
        wb = load_workbook(BytesIO(self.download(kind=kind).content))
        ws = wb[sheet]
        for r in rows:
            ws.append(r)
        buf = BytesIO()
        wb.save(buf)
        return SimpleUploadedFile('rempli.xlsx', buf.getvalue())

    def test_filled_checklist_template_imports_cleanly_and_ignores_examples(self):
        f = self._filled('ALL', 'Checklist', [['INC-01', 'Incendie', '', 'Détection ?', 'Consigne', 'Plan', 'Observation directe', 'Oui'],
                                              ['ELE-01', 'Électricité', 'Chaîne du froid', 'Thermographie ?', '', '', 'Essai documenté', 'Non'],
                                              ['INC-02', None, None, None, None, None, None, None]])  # emplacement vide
        job = self.preview(f).data
        self.assertEqual(job['errors'], [])
        st = job['stats']
        self.assertEqual((st['to_create'], st['errors'], st['blank_ignored']), (2, 0, 3))  # 2 exemples + 1 emplacement vide
        self.apply(job['id'])
        self.assertEqual(sorted(Question.objects.values_list('code', flat=True)), ['ELE-01', 'INC-01'])
        self.assertFalse(Question.objects.get(code='ELE-01').is_required)
        self.assertEqual(ActivityModule.objects.get().label, 'Chaîne du froid')

    def test_filled_sites_template_imports_cleanly(self):
        f = self._filled('ALL', 'Sites', [['S-1', 'Usine A', 'Zone 1', 'Abidjan', 'Huilerie', 'YESHI SA']])
        job = self.preview(f, 'SITES').data
        self.assertEqual((job['stats']['to_create'], job['stats']['errors'], job['stats']['blank_ignored']), (1, 0, 1))
