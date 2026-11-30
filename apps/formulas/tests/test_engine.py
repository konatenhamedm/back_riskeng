from decimal import Decimal

from django.test import SimpleTestCase

from apps.formulas.domain import engine as e
from apps.formulas.domain.catalog import CATALOG


def ev(expr, **vals):
    return e.evaluate(expr, vals)


class ArithmeticTests(SimpleTestCase):
    def test_decimal_precision_not_float(self):
        self.assertEqual(ev('0.1 + 0.2').value, Decimal('0.3'))
        self.assertEqual(ev('1/3 * 3').value.quantize(Decimal('0.0001')), Decimal('1.0000'))
        self.assertEqual(ev('123456789012345678.123456789 + 1').value, Decimal('123456789012345679.123456789'))

    def test_precedence_parentheses_unary_and_power(self):
        self.assertEqual(ev('2 + 3 * 4').value, 14)
        self.assertEqual(ev('(2 + 3) * 4').value, 20)
        self.assertEqual(ev('-a + 5', a=2).value, 3)
        self.assertEqual(ev('2 ** 3').value, 8)

    def test_variables_are_case_insensitive(self):
        self.assertEqual(ev('Surface * 2', surface=5).value, 10)


class FrenchSyntaxTests(SimpleTestCase):
    def test_french_operators_separators_and_decimal_comma(self):
        self.assertEqual(ev('SI(a ≥ 10; a × 0,5; 0)', a=20).value, Decimal('10.0'))
        self.assertEqual(ev('MAX(1,5; 2,25)').value, Decimal('2.25'))
        self.assertEqual(ev('ARRONDI(10 ÷ 3; 2)').value, Decimal('3.33'))
        self.assertEqual(ev('=a − b', a=7, b=2).value, 5)

    def test_single_equals_is_equality_and_english_aliases_work(self):
        self.assertEqual(ev('IF(a = 1, 10, 20)', a=1).value, 10)
        self.assertEqual(ev('SI(a <> 1; 10; 20)', a=1).value, 20)
        self.assertEqual(ev('SOMME(1; 2; 3)').value, 6)
        self.assertEqual(ev('SI(ET(a > 0; a < 10); 1; 0)', a=5).value, 1)
        self.assertEqual(ev('SI(NON(a > 0); 1; 0)', a=5).value, 0)

    def test_rounding_is_half_up(self):
        self.assertEqual(ev('ARRONDI(2.5; 0)').value, 3)
        self.assertEqual(ev('ARRONDI(-12.195121951; 2)').value, Decimal('-12.20'))


class MissingZeroAndBlockingTests(SimpleTestCase):
    def test_missing_input_is_incomplete_but_zero_is_a_value(self):
        r = ev('a * b', a=5, b=None)
        self.assertEqual((r.status, r.value, r.missing), (e.INCOMPLETE, None, ['b']))
        self.assertIn('À compléter', r.message)
        z = ev('a * b', a=5, b=0)
        self.assertEqual((z.status, z.value), (e.OK, Decimal('0')))

    def test_optional_variable_defaults_to_zero_when_absent(self):
        r = e.evaluate('a + b', {'a': 5, 'b': None}, required=['a'])
        self.assertEqual((r.status, r.value), (e.OK, Decimal('5')))

    def test_blocking_validation_with_message(self):
        r = e.evaluate('60 * v / d', {'v': 300, 'd': 0}, validations=[{'expr': 'd > 0', 'message': 'Débit requis'}])
        self.assertEqual((r.status, r.message, r.value), (e.BLOCKED, 'Débit requis', None))

    def test_division_by_zero_is_an_error_not_a_crash(self):
        r = ev('a / b', a=1, b=0)
        self.assertEqual((r.status, r.value), (e.ERROR, None))

    def test_result_must_be_a_number(self):
        self.assertEqual(ev('a > 1', a=2).status, e.ERROR)
        self.assertEqual(ev('SI(a; 1; 2)', a=2).status, e.ERROR)

    def test_unknown_variable_rejected_when_allowed_list_given(self):
        with self.assertRaises(e.FormulaError) as c:
            e.evaluate('a + zz', {'a': 1}, allowed=['a'])
        self.assertEqual(c.exception.kind, 'unknown_variable')


class SecurityTests(SimpleTestCase):
    """Les formules sont saisies par des utilisateurs : aucune exécution de code."""

    def test_forbidden_constructs(self):
        for bad in ("__import__('os').system('ls')", 'a.__class__', '[1,2]', "'texte'", 'lambda: 1', 'a[0]', '(x for x in a)', 'open("f")', 'eval("1")',
                    'a if b else c', 'a // b', 'a % b', '1 << 2', '"a" * 3', 'print(1)', 'abs.__call__(1)', '{1: 2}', 'a := 1'):
            with self.assertRaises(e.FormulaError, msg=bad):
                e.parse(bad)

    def test_limits(self):
        with self.assertRaises(e.FormulaError):
            e.parse('1+' * 400 + '1')
        self.assertEqual(ev('2 ** 7').status, e.ERROR)         # puissance bornée
        self.assertEqual(ev('2 ** 0.5').status, e.ERROR)
        with self.assertRaises(e.FormulaError):
            e.parse('')

    def test_syntax_error_is_friendly(self):
        with self.assertRaises(e.FormulaError) as c:
            e.parse('a + * b')
        self.assertIn('Syntaxe', c.exception.message)

    def test_huge_numbers_do_not_hang(self):
        self.assertIn(ev('9999999999999999999999999 ** 6 * 9999999999999999999999999 ** 6').status, (e.OK, e.ERROR))


class CatalogueTests(SimpleTestCase):
    """Les formules d'origine satisfont leurs propres cas d'essai (R05, R06 inclus) et n'utilisent que leurs variables déclarées."""

    def test_every_default_formula_passes_its_test_cases(self):
        for f in CATALOG:
            names = [v['name'] for v in f['variables']]
            required = [v['name'] for v in f['variables'] if v['required']]
            res = e.run_cases(f['expression'], f['test_cases'], validations=f['validations'], required=required, allowed=names)
            self.assertTrue(res, f['code'])
            for r in res:
                self.assertTrue(r['ok'], f"{f['code']} / {r['name']} : {r['detail']}")

    def test_r05_r06_acceptance_values(self):
        by = {f['code']: f for f in CATALOG}
        run = lambda code, inp: e.evaluate(by[code]['expression'], inp, validations=by[code]['validations'])  # noqa: E731
        self.assertEqual(run('BUILDING_VALUE', {'surface_retenue': 1000, 'cout_unitaire': 200000, 'couts_annexes': 5000000}).value, Decimal(205000000))
        self.assertEqual(run('CAPITAL_GAP', {'declare': 180000000, 'evalue': 205000000}).value, Decimal(-25000000))
        pct = run('CAPITAL_GAP_PCT', {'declare': 180000000, 'evalue': 205000000}).value
        self.assertEqual(pct.quantize(Decimal('0.01')), Decimal('-12.20'))
        pe = run('PE_PERIOD', {'ca_attendu': 100e6, 'ca_residuel': 40e6, 'taux_marge': 30, 'economies_charges_fixes': 2e6, 'frais_supplementaires': 3e6}).value
        self.assertEqual(pe, Decimal(19000000))
        self.assertEqual(run('SCENARIO_TOTAL', {'dm_nets': 50e6, 'pe_total': pe}).value, Decimal(69000000))
