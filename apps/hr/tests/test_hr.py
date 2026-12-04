import re
from io import BytesIO

from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import load_workbook
from rest_framework.test import APITestCase

from apps.accounts.models import AuditLog, User
from apps.common.roles import Role
from apps.directory.application.use_cases import CreateSiteUseCase
from apps.directory.models import Organization
from apps.hr.application import excel
from apps.hr.models import Employee, HrAccess

PWD = 'Mot-de-passe-solide-1'


def workbook_bytes(rows, header=None):
    """Remplit le vrai modèle téléchargeable avec `rows` (liste de listes dans l'ordre des colonnes)."""
    wb = load_workbook(BytesIO(excel.build_template(['Usine A'])))
    ws = wb[excel.SHEET]
    ws.delete_rows(2, 5)
    for r, values in enumerate(rows, start=2):
        for c, v in enumerate(values, start=1):
            ws.cell(row=r, column=c, value=v)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        mk = lambda e, role: User.objects.create_user(e, PWD, first_name='X', last_name=role, role=role)  # noqa: E731
        self.admin, self.eng = mk('admin@r.test', Role.ADMIN), mk('eng@r.test', Role.ENGINEER)
        self.hr, self.hr2 = mk('rh@a.test', Role.HR), mk('rh@b.test', Role.HR)
        self.a = Organization.objects.create(name='Savane SA')
        self.b = Organization.objects.create(name='Horizon SARL')
        self.site_a = CreateSiteUseCase().execute(name='Usine A', operating_company=self.a)
        HrAccess.objects.create(user=self.hr, organization=self.a)
        HrAccess.objects.create(user=self.hr2, organization=self.b)

    def auth(self, email):
        self.client.credentials()
        r = self.client.post('/api/v1/auth/login/', {'email': email, 'password': PWD}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")

    def emp(self, org=None, mat='E1', **kw):
        return Employee.objects.create(organization=org or self.a, matricule=mat, last_name=kw.pop('last_name', 'Kone'), first_name=kw.pop('first_name', 'Awa'), **kw)


class AccessScopeTests(Base):
    def test_hr_only_sees_their_companies(self):
        self.emp(self.a, 'A1'); self.emp(self.b, 'B1')
        self.auth('rh@a.test')
        r = self.client.get('/api/v1/hr/employees/')
        self.assertEqual([e['matricule'] for e in r.data['results']], ['A1'])
        self.assertEqual([o['name'] for o in self.client.get('/api/v1/hr/organizations/').data], ['Savane SA'])
        other = self.emp(self.b, 'B2')
        self.assertEqual(self.client.get(f'/api/v1/hr/employees/{other.pk}/').status_code, 404)
        self.assertEqual(self.client.post('/api/v1/hr/employees/', {'organization': str(self.b.pk), 'matricule': 'X', 'last_name': 'N', 'first_name': 'P'}, format='json').status_code, 403)

    def test_site_choices_scoped(self):
        self.auth('rh@a.test')
        self.assertEqual([x['name'] for x in self.client.get(f'/api/v1/hr/organizations/{self.a.pk}/sites/').data], ['Usine A'])
        self.assertEqual(self.client.get(f'/api/v1/hr/organizations/{self.b.pk}/sites/').status_code, 404)

    def test_admin_sees_everything(self):
        self.emp(self.a, 'A1'); self.emp(self.b, 'B1')
        self.auth('admin@r.test')
        self.assertEqual(self.client.get('/api/v1/hr/employees/').data['count'], 2)

    def test_ended_access_removes_visibility_but_keeps_history(self):
        self.emp(self.a, 'A1')
        self.auth('admin@r.test')
        acc = HrAccess.objects.get(user=self.hr)
        self.assertEqual(self.client.post(f'/api/v1/hr/accesses/{acc.pk}/end/').status_code, 200)
        self.auth('rh@a.test')
        self.assertEqual(self.client.get('/api/v1/hr/employees/').data['count'], 0)
        self.assertTrue(HrAccess.objects.filter(pk=acc.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action='HR_ACCESS_REVOKE').exists())

    def test_cabinet_staff_and_hr_are_walled_off_both_ways(self):
        self.auth('eng@r.test')
        self.assertEqual(self.client.get('/api/v1/hr/employees/').status_code, 403)
        self.auth('rh@a.test')
        for url in ('/api/v1/missions/', '/api/v1/directory/organizations/', '/api/v1/auth/users/', '/api/v1/actions/', '/api/v1/quality/dashboard/'):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.get('/api/v1/auth/me/').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/hr/accesses/').status_code, 403)   # réservé à l'admin

    def test_hr_users_hidden_from_cabinet_user_list(self):
        self.auth('admin@r.test')
        emails = {u['email'] for u in self.client.get('/api/v1/auth/users/').data['results']}
        self.assertNotIn('rh@a.test', emails)
        self.assertEqual(self.client.post('/api/v1/auth/invitations/', {'email': 'n@x.test', 'role': 'HR'}, format='json').status_code, 400)


class EmployeeCrudTests(Base):
    def setUp(self):
        super().setUp()
        self.auth('rh@a.test')

    def test_create_update_deactivate(self):
        r = self.client.post('/api/v1/hr/employees/', {'organization': str(self.a.pk), 'matricule': 'E9', 'last_name': 'Traoré', 'first_name': 'Ibra', 'email': 'I@A.test', 'site': str(self.site_a.pk)}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data['email'], 'i@a.test')
        pk = r.data['id']
        self.assertEqual(self.client.patch(f'/api/v1/hr/employees/{pk}/', {'job_title': 'Chef'}, format='json').data['job_title'], 'Chef')
        dup = self.client.post('/api/v1/hr/employees/', {'organization': str(self.a.pk), 'matricule': 'e9', 'last_name': 'N', 'first_name': 'P'}, format='json')
        self.assertEqual(dup.status_code, 409)
        self.assertFalse(self.client.post(f'/api/v1/hr/employees/{pk}/deactivate/').data['is_active'])
        self.assertTrue(AuditLog.objects.filter(action='EMPLOYEE_CREATE').exists() and AuditLog.objects.filter(action='EMPLOYEE_DEACTIVATE').exists())

    def test_site_must_belong_to_company(self):
        other = CreateSiteUseCase().execute(name='Autre', operating_company=self.b)
        r = self.client.post('/api/v1/hr/employees/', {'organization': str(self.a.pk), 'matricule': 'E9', 'last_name': 'N', 'first_name': 'P', 'site': str(other.pk)}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_filters(self):
        self.emp(mat='E1', last_name='Alpha'); self.emp(mat='E2', last_name='Beta', is_active=False)
        self.assertEqual(self.client.get('/api/v1/hr/employees/?status=active').data['count'], 1)
        self.assertEqual(self.client.get('/api/v1/hr/employees/?q=bet').data['count'], 1)


class ImportTests(Base):
    def setUp(self):
        super().setUp()
        self.auth('rh@a.test')

    def upload(self, data, url='import/preview/', **extra):
        f = SimpleUploadedFile('e.xlsx', data, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        return self.client.post(f'/api/v1/hr/employees/{url}', {'organization': str(self.a.pk), 'file': f, **extra}, format='multipart')

    def test_template_download_and_roundtrip(self):
        r = self.client.get(f'/api/v1/hr/employees/template/?organization={self.a.pk}')
        self.assertEqual(r.status_code, 200)
        self.assertIn('RISKENG_Modele_Employes', r['Content-Disposition'])
        wb = load_workbook(BytesIO(r.content))
        self.assertIn(excel.SHEET, wb.sheetnames)
        self.assertEqual(wb['Établissements']['A2'].value, 'Usine A')
        # le modèle tel quel (exemples seulement) s'importe sans erreur ni ligne
        p = self.upload(r.content).data
        self.assertEqual((p['stats']['rows_read'], p['stats']['errors']), (0, 0))
        self.assertEqual(self.client.get(f'/api/v1/hr/employees/template/?organization={self.b.pk}').status_code, 403)

    def test_preview_writes_nothing_and_reports_row_errors(self):
        data = workbook_bytes([
            ['E1', 'Kone', 'Awa', 'awa@a.test', '', '', '', 'Usine A', '15/03/2021', 'En poste'],
            ['E2', '', 'Sans nom', 'pas-un-mail', '', '', '', 'Inconnu', '31/31/2020', 'Autre'],
            ['E1', 'Doublon', 'X', '', '', '', '', '', '', ''],
        ])
        p = self.upload(data).data
        self.assertEqual(Employee.objects.count(), 0)
        self.assertEqual((p['stats']['to_create'], p['stats']['errors']), (1, 2))   # 2 lignes en erreur (et non 6 problèmes)
        self.assertGreater(p['error_total'], 2)
        fields = {(e['row'], e['field']) for e in p['errors']}
        self.assertTrue({(3, 'Nom'), (3, 'E-mail'), (3, 'Établissement'), (3, 'Date d’embauche'), (3, 'Statut'), (4, 'Matricule')} <= fields, fields)

    def test_apply_creates_then_reimport_updates_without_duplicates(self):
        rows = [['E1', 'Kone', 'Awa', 'awa@a.test', '', 'Comptable', '', 'Usine A', '15/03/2021', ''], ['E2', 'Traore', 'Ibra', '', '', '', '', '', '', '']]
        r = self.upload(workbook_bytes(rows), 'import/').data
        self.assertEqual((r['created'], r['updated']), (2, 0))
        e1 = Employee.objects.get(matricule='E1')
        self.assertEqual((e1.site, str(e1.hire_date), e1.job_title), (self.site_a, '2021-03-15', 'Comptable'))
        rows[0][5] = 'DAF'
        r = self.upload(workbook_bytes(rows), 'import/').data
        self.assertEqual((r['created'], r['updated'], r['unchanged']), (0, 1, 1))
        self.assertEqual(Employee.objects.count(), 2)
        self.assertEqual(AuditLog.objects.filter(action='EMPLOYEE_IMPORT').count(), 2)

    def test_errors_block_unless_skipped(self):
        data = workbook_bytes([['E1', 'Kone', 'Awa', '', '', '', '', '', '', ''], ['', 'Sans matricule', 'X', '', '', '', '', '', '', '']])
        r = self.upload(data, 'import/')
        self.assertEqual((r.status_code, r.data['code']), (422, 'import_has_errors'))
        self.assertEqual(Employee.objects.count(), 0)
        r = self.upload(data, 'import/', skip_errors='true')
        self.assertEqual((r.data['created'], r.data['skipped_errors']), (1, 1))

    def test_bad_files(self):
        self.assertEqual(self.upload(b'pas un excel').data['code'], 'bad_workbook')
        wb = load_workbook(BytesIO(excel.build_template()))
        wb[excel.SHEET]['B1'] = 'Autre titre'
        out = BytesIO(); wb.save(out)
        self.assertEqual(self.upload(out.getvalue()).data['code'], 'missing_columns')

    def test_cannot_import_into_other_company(self):
        f = SimpleUploadedFile('e.xlsx', excel.build_template())
        r = self.client.post('/api/v1/hr/employees/import/preview/', {'organization': str(self.b.pk), 'file': f}, format='multipart')
        self.assertEqual(r.status_code, 403)

    def test_without_create_accounts_no_mail_with_it_invitations_sent(self):
        rows = [['E1', 'Kone', 'Awa', 'awa@a.test', '', '', '', '', '', ''], ['E2', 'Traore', 'Ibra', '', '', '', '', '', '', ''],
                ['E3', 'Sora', 'Moussa', 'cabinet@x.test', '', '', '', '', '', '']]
        User.objects.create_user('cabinet@x.test', PWD, role=Role.ENGINEER)
        r = self.upload(workbook_bytes(rows), 'import/').data
        self.assertIsNone(r['accounts'])
        self.assertEqual(len(mail.outbox), 0)
        prev = self.upload(workbook_bytes(rows), 'import/preview/', create_accounts='true').data['stats']
        self.assertEqual((prev['accounts_eligible'], prev['without_email']), (1, 1))
        mail.outbox.clear()
        r = self.upload(workbook_bytes(rows), 'import/', create_accounts='true').data
        self.assertEqual(r['accounts']['invited'], 1)
        self.assertEqual(len(mail.outbox), 1)
        reasons = {s['matricule']: s['reason'] for s in r['accounts']['skipped']}
        self.assertEqual(set(reasons), {'E2', 'E3'})


class AccountGenerationTests(Base):
    def accept(self, token, first='Awa', last='K'):
        self.client.credentials()
        return self.client.post('/api/v1/auth/accept-invitation/', {'token': token, 'password': PWD, 'first_name': first, 'last_name': last}, format='json')

    def test_invite_accept_links_employee_and_gives_minimal_access(self):
        emp = self.emp(mat='E1', email='awa@a.test', first_name='Awa', last_name='Kone')
        self.auth('rh@a.test')
        self.assertEqual(self.client.post(f'/api/v1/hr/employees/{emp.pk}/invite/').status_code, 200)
        self.assertEqual(self.client.get(f'/api/v1/hr/employees/{emp.pk}/').data['account'], 'invited')
        token = re.search(r'token=(\S+)', mail.outbox[-1].body).group(1)
        self.assertEqual(self.accept(token, 'Quelquun', 'Dautre').status_code, 201)
        emp.refresh_from_db()
        self.assertEqual((emp.user.role, emp.user.first_name), (Role.EMPLOYEE, 'Awa'))   # identité = fiche RH
        self.auth('awa@a.test')
        me = self.client.get('/api/v1/auth/me/').data
        self.assertEqual(me['organizations'], [{'id': str(self.a.pk), 'name': 'Savane SA'}])
        self.assertEqual(self.client.get('/api/v1/hr/me/').data['matricule'], 'E1')
        for url in ('/api/v1/hr/employees/', '/api/v1/missions/', '/api/v1/directory/sites/', '/api/v1/actions/'):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_invite_rules(self):
        self.auth('rh@a.test')
        no_mail, left = self.emp(mat='E1'), self.emp(mat='E2', email='x@a.test', is_active=False)
        self.assertEqual(self.client.post(f'/api/v1/hr/employees/{no_mail.pk}/invite/').status_code, 422)
        self.assertEqual(self.client.post(f'/api/v1/hr/employees/{left.pk}/invite/').status_code, 422)
        self.emp(mat='E3', email='ok@a.test'); self.emp(self.b, 'B1', email='b@b.test')
        r = self.client.post('/api/v1/hr/employees/invite-batch/', {'organization': str(self.a.pk)}, format='json').data
        self.assertEqual(r['invited'], 1)   # E3 seulement : pas de mail / parti exclus d'office, l'autre entreprise intouchée
        self.assertEqual(self.client.post('/api/v1/hr/employees/invite-batch/', {'organization': str(self.b.pk)}, format='json').status_code, 403)

    def test_deactivating_employee_revokes_account_sessions(self):
        emp = self.emp(mat='E1', email='awa@a.test')
        u = User.objects.create_user('awa@a.test', PWD, role=Role.EMPLOYEE)
        emp.user = u; emp.save()
        self.auth('awa@a.test')
        token = self.client._credentials['HTTP_AUTHORIZATION']
        self.auth('rh@a.test')
        self.client.post(f'/api/v1/hr/employees/{emp.pk}/deactivate/')
        u.refresh_from_db()
        self.assertFalse(u.is_active)
        self.client.credentials(HTTP_AUTHORIZATION=token)
        self.assertIn(self.client.get('/api/v1/auth/me/').status_code, (401, 403))


class HrAccessGrantTests(Base):
    def setUp(self):
        super().setUp()
        self.auth('admin@r.test')

    def test_grant_to_new_person_sends_invitation_then_accept_creates_access(self):
        r = self.client.post('/api/v1/hr/accesses/grant/', {'email': 'new@rh.test', 'organization': str(self.a.pk)}, format='json')
        self.assertEqual((r.status_code, r.data['status']), (201, 'invited'))
        self.assertEqual(len(self.client.get('/api/v1/hr/accesses/invitations/').data), 1)
        token = re.search(r'token=(\S+)', mail.outbox[-1].body).group(1)
        self.client.credentials()
        self.client.post('/api/v1/auth/accept-invitation/', {'token': token, 'password': PWD, 'first_name': 'N', 'last_name': 'RH'}, format='json')
        u = User.objects.get(email='new@rh.test')
        self.assertEqual(u.role, Role.HR)
        self.assertTrue(HrAccess.objects.get(user=u).is_current)

    def test_external_hr_firm_gets_several_companies(self):
        r = self.client.post('/api/v1/hr/accesses/grant/', {'email': 'rh@a.test', 'organization': str(self.b.pk)}, format='json')
        self.assertEqual(r.data['status'], 'granted')
        self.auth('rh@a.test')
        self.assertEqual({o['name'] for o in self.client.get('/api/v1/hr/organizations/').data}, {'Savane SA', 'Horizon SARL'})
        self.auth('admin@r.test')
        self.assertEqual(self.client.post('/api/v1/hr/accesses/grant/', {'email': 'rh@a.test', 'organization': str(self.b.pk)}, format='json').status_code, 409)

    def test_cannot_grant_to_non_hr_account(self):
        r = self.client.post('/api/v1/hr/accesses/grant/', {'email': 'eng@r.test', 'organization': str(self.a.pk)}, format='json')
        self.assertEqual(r.status_code, 409)

    def test_regrant_after_end(self):
        acc = HrAccess.objects.get(user=self.hr)
        self.client.post(f'/api/v1/hr/accesses/{acc.pk}/end/')
        self.assertEqual(self.client.post('/api/v1/hr/accesses/grant/', {'email': 'rh@a.test', 'organization': str(self.a.pk)}, format='json').data['status'], 'granted')
        acc.refresh_from_db()
        self.assertTrue(acc.is_current)
