from django.core.cache import cache
from rest_framework.test import APITestCase

from apps.accounts.models import AuditLog, User
from apps.common.roles import Role
from apps.formulas.application.service import Registry

PWD = 'Mot-de-passe-solide-1'
BASE = '/api/v1/formulas'


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user('a@r.test', PWD, first_name='A', last_name='A', role=Role.ADMIN)
        self.rev = User.objects.create_user('r@r.test', PWD, first_name='R', last_name='R', role=Role.REVIEWER)
        self.eng = User.objects.create_user('e@r.test', PWD, first_name='E', last_name='E', role=Role.ENGINEER)
        self.as_user(self.admin)

    def as_user(self, u):
        r = self.client.post('/api/v1/auth/login/', {'email': u.email, 'password': PWD}, format='json')
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")

    def get(self, code):
        return self.client.get(f'{BASE}/formulas/{code}/').data

    def save(self, code, **body):
        return self.client.post(f'{BASE}/formulas/{code}/versions/', body, format='json')


class PermissionTests(Base):
    def test_builtin_formulas_exist_and_roles_are_enforced(self):
        r = self.client.get(f'{BASE}/formulas/')
        self.assertEqual(len(r.data), 11)
        self.assertEqual({'BUILDING_VALUE', 'PE_PERIOD', 'WATER_AUTONOMY'} <= {f['code'] for f in r.data}, True)
        self.as_user(self.rev)
        self.assertEqual(self.client.get(f'{BASE}/formulas/').status_code, 200)               # le relecteur lit
        self.assertEqual(self.save('BUILDING_VALUE', expression='1').status_code, 403)       # seul l'admin modifie
        self.assertEqual(self.client.post(f'{BASE}/parameters/', {'code': 'p_x', 'label': 'x', 'value': '1'}, format='json').status_code, 403)
        self.as_user(self.eng)
        self.assertEqual(self.client.get(f'{BASE}/formulas/').status_code, 403)


class EditingTests(Base):
    def test_changing_a_formula_is_guarded_by_its_test_cases(self):
        cur = self.get('BUILDING_VALUE')['current']
        new = 'surface_retenue * cout_unitaire * 1.1 + couts_annexes'
        r = self.save('BUILDING_VALUE', expression=new, variables=cur['variables'], validations=cur['validations'], test_cases=cur['test_cases'])
        self.assertEqual((r.status_code, r.data['code']), (422, 'formula_tests_failed'))      # R05 (205 M) ne passe plus : refusé
        self.assertTrue(any(not x['ok'] for x in r.data['results']))
        self.assertEqual(self.get('BUILDING_VALUE')['current']['version_no'], 1)              # rien n'a changé
        cases = [{'name': 'Majoration de 10 %', 'inputs': {'surface_retenue': 1000, 'cout_unitaire': 200000, 'couts_annexes': 5000000}, 'expected': '225000000'}]
        ok = self.save('BUILDING_VALUE', expression=new, test_cases=cases, comment='Majoration de 10 % demandée par le cabinet')
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual((ok.data['current']['version_no'], ok.data['version_count']), (2, 2))
        self.assertEqual([h['version_no'] for h in self.client.get(f'{BASE}/formulas/BUILDING_VALUE/history/').data], [2, 1])  # historique conservé
        self.assertTrue(AuditLog.objects.filter(action='VALUE_EDIT', after__formula='BUILDING_VALUE', after__version=2).exists())

    def test_new_formula_applies_to_new_calculations_and_records_its_version(self):
        reg = Registry.load()
        self.assertEqual(str(reg.compute('BUILDING_VALUE', {'surface_retenue': 1000, 'cout_unitaire': 200000, 'couts_annexes': 5000000}).value), '205000000')
        self.save('BUILDING_VALUE', expression='surface_retenue * cout_unitaire', test_cases=[{'inputs': {'surface_retenue': 2, 'cout_unitaire': 3, 'couts_annexes': 0}, 'expected': '6'}])
        calc = Registry.load().compute('BUILDING_VALUE', {'surface_retenue': 1000, 'cout_unitaire': 200000, 'couts_annexes': 5000000})
        self.assertEqual((str(calc.value), calc.version_no), ('200000000', 2))

    def test_invalid_expressions_are_rejected_with_a_clear_message(self):
        for expr, kind in (('surface_retenue * * 2', 'syntax'), ('surface_retenue + inconnue', 'unknown_variable'), ("__import__('os')", 'forbidden'), ('a.b', 'forbidden')):
            r = self.save('BUILDING_VALUE', expression=expr)
            self.assertEqual((r.status_code, r.data['code'], r.data['kind']), (400, 'invalid_formula', kind), expr)

    def test_builtin_variable_names_are_frozen_but_labels_and_required_flags_editable(self):
        cur = self.get('BUILDING_VALUE')['current']
        variables = [{**v, 'label': 'Surface retenue (SHON)'} if v['name'] == 'surface_retenue' else v for v in cur['variables']] + [{'name': 'intrus', 'label': 'x'}]
        variables = [{**v, 'required': True} if v['name'] == 'couts_annexes' else v for v in variables]
        ok = self.save('BUILDING_VALUE', expression=cur['expression'], variables=variables, validations=cur['validations'], test_cases=cur['test_cases'] + [
            {'name': 'annexes manquantes deviennent obligatoires', 'inputs': {'surface_retenue': 1, 'cout_unitaire': 1, 'couts_annexes': None}, 'expected_status': 'INCOMPLETE'}])
        self.assertEqual(ok.status_code, 200, ok.data)
        names = [v['name'] for v in ok.data['current']['variables']]
        self.assertNotIn('intrus', names)
        self.assertEqual(next(v for v in ok.data['current']['variables'] if v['name'] == 'surface_retenue')['label'], 'Surface retenue (SHON)')

    def test_reset_restores_the_original_as_a_new_version(self):
        self.save('BUILDING_VALUE', expression='surface_retenue', test_cases=[{'inputs': {'surface_retenue': 5, 'cout_unitaire': 1, 'couts_annexes': 0}, 'expected': '5'}])
        r = self.client.post(f'{BASE}/formulas/BUILDING_VALUE/reset/')
        self.assertEqual((r.data['current']['version_no'], r.data['current']['expression']), (3, 'surface_retenue * cout_unitaire + couts_annexes'))

    def test_run_tests_on_current_version(self):
        r = self.client.post(f'{BASE}/formulas/PE_PERIOD/run-tests/')
        self.assertTrue(r.data['ok'])
        self.assertIn('R06', r.data['results'][0]['name'])


class CustomFormulaAndParameterTests(Base):
    def test_custom_formula_lifecycle(self):
        body = {'code': 'RATIO_SINISTRALITE', 'label': 'Ratio sinistres / primes', 'unit': '%', 'decimals': 1, 'expression': 'sinistres / primes * 100',
                'variables': [{'name': 'sinistres', 'label': 'Sinistres', 'unit': 'FCFA'}, {'name': 'primes', 'label': 'Primes', 'unit': 'FCFA'}],
                'validations': [{'expr': 'primes > 0', 'message': 'Primes > 0'}], 'test_cases': [{'inputs': {'sinistres': 30, 'primes': 120}, 'expected': '25.0'}]}
        r = self.client.post(f'{BASE}/formulas/', body, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertFalse(r.data['is_builtin'])
        self.assertEqual(self.client.post(f'{BASE}/formulas/', body, format='json').status_code, 409)
        self.assertEqual(self.client.post(f'{BASE}/formulas/', {**body, 'code': 'bad code'}, format='json').status_code, 400)
        calc = Registry.load().compute('RATIO_SINISTRALITE', {'sinistres': 30, 'primes': 120})
        self.assertEqual(calc.display, '25.0')
        self.assertEqual(self.client.delete(f'{BASE}/formulas/RATIO_SINISTRALITE/').status_code, 204)

    def test_builtin_cannot_be_deleted(self):
        self.assertEqual(self.client.delete(f'{BASE}/formulas/PE_PERIOD/').data['code'], 'builtin_formula')

    def test_parameters_are_usable_in_formulas_and_protected_while_used(self):
        self.assertEqual(self.client.post(f'{BASE}/parameters/', {'code': 'TVA', 'label': 'TVA', 'value': '18'}, format='json').status_code, 400)
        self.assertEqual(self.client.post(f'{BASE}/parameters/', {'code': 'p_tva', 'label': 'TVA', 'value': '18', 'unit': '%'}, format='json').status_code, 201)
        r = self.save('BUILDING_VALUE', expression='(surface_retenue * cout_unitaire + couts_annexes) * (1 + p_tva / 100)',
                      test_cases=[{'inputs': {'surface_retenue': 1000, 'cout_unitaire': 200000, 'couts_annexes': 5000000}, 'expected': '241900000'}])
        self.assertEqual(r.status_code, 200, r.data)
        calc = Registry.load().compute('BUILDING_VALUE', {'surface_retenue': 1000, 'cout_unitaire': 200000, 'couts_annexes': 5000000})
        self.assertEqual(str(calc.value), '241900000.00000000')
        pid = self.client.get(f'{BASE}/parameters/').data[0]['id']
        self.assertEqual(self.client.delete(f'{BASE}/parameters/{pid}/').data['code'], 'parameter_in_use')
        self.client.post(f'{BASE}/formulas/BUILDING_VALUE/reset/')
        self.assertEqual(self.client.delete(f'{BASE}/parameters/{pid}/').status_code, 204)
        self.assertEqual(self.save('BUILDING_VALUE', expression='surface_retenue * p_inconnu').data['code'], 'invalid_formula')


class EvaluateEndpointTests(Base):
    def post(self, **body):
        return self.client.post(f'{BASE}/evaluate/', body, format='json')

    def test_live_preview_returns_value_missing_and_variables(self):
        r = self.post(expression='(ca_attendu − ca_residuel) × taux / 100 − eco + frais', values={'ca_attendu': 100000000, 'ca_residuel': 40000000, 'taux': 30, 'eco': 2000000, 'frais': 3000000})
        self.assertEqual((r.data['status'], r.data['value']), ('OK', '19000000'))                     # R06 saisie « à la française »
        self.assertEqual(r.data['variables'], ['ca_attendu', 'ca_residuel', 'eco', 'frais', 'taux'])
        m = self.post(expression='a * b', values={'a': 5})
        self.assertEqual((m.data['status'], m.data['missing']), ('INCOMPLETE', ['b']))
        b = self.post(expression='60 * v / d', values={'v': 300, 'd': 0}, validations=[{'expr': 'd > 0', 'message': 'Débit > 0'}])
        self.assertEqual((b.data['status'], b.data['message']), ('BLOCKED', 'Débit > 0'))

    def test_syntax_errors_are_reported_not_raised(self):
        r = self.post(expression='a + * b', values={})
        self.assertEqual((r.status_code, r.data['status']), (200, 'SYNTAX'))
        self.assertEqual(self.post(expression="__import__('os')", values={}).data['kind'], 'forbidden')

    def test_reviewer_may_use_the_sandbox_engineer_may_not(self):
        self.as_user(self.rev)
        self.assertEqual(self.post(expression='1 + 1').data['value'], '2')
        self.as_user(self.eng)
        self.assertEqual(self.post(expression='1 + 1').status_code, 403)

    def test_meta_lists_functions(self):
        self.assertTrue(any('SI(' in f['signature'] for f in self.client.get(f'{BASE}/meta/').data['functions']))
