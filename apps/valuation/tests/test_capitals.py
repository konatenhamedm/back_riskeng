from decimal import Decimal

from apps.accounts.models import AuditLog
from apps.inspections.tests.helpers import FieldBase
from apps.missions.infrastructure.models import MissionSite
from apps.valuation.infrastructure.models import CapitalReconciliation

V = '/api/v1/valuation'


class Base(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def q(self, ms=None):
        return {'mission_site': str((ms or self.ms).pk)}

    def building(self, **kw):
        body = {'mission_site': str(self.ms.pk), 'name': 'Entrepôt', 'retained_surface_m2': '1000', 'unit_rebuild_cost': '200000', 'ancillary_costs': '5000000', **kw}
        r = self.client.post(f'{V}/buildings/', body, format='json')
        assert r.status_code == 201, r.data
        return r.data

    def capitals(self, ms=None):
        r = self.client.get(f'{V}/capitals/', self.q(ms))
        assert r.status_code == 200, r.data
        return r.data

    def cat(self, name, ms=None):
        return next(c for c in self.capitals(ms)['categories'] if c['category'] == name)

    def declare(self, category, value, **kw):
        return self.client.patch(f'{V}/capitals/{category}/?mission_site={self.ms.pk}', {'declared': value, **kw}, format='json')

    def edit_formula(self, code, expression, cases):
        self.as_user(self.admin)
        r = self.client.post(f'/api/v1/formulas/formulas/{code}/versions/', {'expression': expression, 'test_cases': cases, 'comment': 'test'}, format='json')
        assert r.status_code == 200, r.data
        self.as_user(self.e1)


class R05Tests(Base):
    def test_r05_building_value_and_gap(self):
        b = self.building()
        self.assertEqual((b['calc']['status'], b['calc']['value']), ('OK', '205000000'))        # 1 000 m² × 200 000 + 5 M = 205 M FCFA
        self.declare('BUILDING', '180000000')
        c = self.cat('BUILDING')
        self.assertEqual(c['evaluation_status'], 'COMPLETE')
        self.assertEqual(Decimal(c['evaluated']), Decimal(205000000))
        self.assertEqual(c['gap']['value'], '-25000000')                                         # écart = déclaré − évalué
        self.assertEqual(c['gap_pct']['display'], '-12.20')                                       # −12,20 %

    def test_r05_removing_the_price_makes_the_evaluation_incomplete(self):
        b = self.building()
        self.declare('BUILDING', '180000000')
        r = self.client.patch(f"{V}/buildings/{b['id']}/", {'unit_rebuild_cost': None}, format='json')
        self.assertEqual((r.data['calc']['status'], r.data['calc']['value'], r.data['calc']['missing']), ('INCOMPLETE', None, ['cout_unitaire']))
        self.assertIn('À compléter', r.data['calc']['message'])
        c = self.cat('BUILDING')
        self.assertEqual((c['evaluation_status'], c['evaluated'], c['gap'], c['gap_pct']), ('INCOMPLETE', None, None, None))
        self.assertEqual(c['incomplete_count'], 1)
        self.assertFalse(self.capitals()['totals']['is_complete'])

    def test_zero_is_a_value_not_a_gap(self):
        b = self.building(unit_rebuild_cost='0', ancillary_costs='0')
        self.assertEqual((b['calc']['status'], Decimal(b['calc']['value'])), ('OK', Decimal(0)))

    def test_optional_annex_costs_default_to_zero_but_price_is_required(self):
        b = self.building(ancillary_costs=None)
        self.assertEqual(Decimal(b['calc']['value']), Decimal(200000000))

    def test_only_included_lines_are_aggregated(self):
        self.building(name='A')
        self.building(name='B (hors capital)', included_in_capital=False)
        c = self.cat('BUILDING')
        self.assertEqual((c['line_count'], c['included_count'], Decimal(c['evaluated'])), (2, 1, Decimal(205000000)))

    def test_no_gap_percent_when_evaluated_is_zero(self):
        self.building(retained_surface_m2='0', unit_rebuild_cost='0', ancillary_costs='0')
        self.declare('BUILDING', '1000')
        c = self.cat('BUILDING')
        self.assertEqual(c['gap']['value'], '1000')
        self.assertEqual((c['gap_pct']['status'], c['gap_pct']['value']), ('BLOCKED', None))
        self.assertIn('strictement positive', c['gap_pct']['message'])

    def test_missing_declared_value_is_to_complete(self):
        self.building()
        c = self.cat('BUILDING')
        self.assertEqual((c['gap']['status'], c['gap']['missing']), ('INCOMPLETE', ['declare']))


class LinesTests(Base):
    def test_equipment_currency_and_fx(self):
        e = self.client.post(f'{V}/equipment/', {'mission_site': str(self.ms.pk), 'name': 'Groupe froid', 'quantity': '2', 'unit_price_fx': '10000', 'currency': 'EUR',
                                                 'fx_rate': '655.957', 'fx_source': 'BCEAO', 'fx_date': '2027-01-20', 'ancillary_fcfa': '100000'}, format='json').data
        self.assertEqual(Decimal(e['calc']['value']), Decimal('13219140'))
        fcfa = self.client.post(f'{V}/equipment/', {'mission_site': str(self.ms.pk), 'name': 'Chariot', 'quantity': '3', 'unit_price_fx': '1500000', 'currency': 'XOF'}, format='json').data
        self.assertEqual(Decimal(fcfa['calc']['value']), Decimal(4500000))                      # FCFA : change implicite 1
        eur = self.client.post(f'{V}/equipment/', {'mission_site': str(self.ms.pk), 'name': 'Sans change', 'quantity': '1', 'unit_price_fx': '10', 'currency': 'EUR'}, format='json').data
        self.assertEqual((eur['calc']['status'], eur['calc']['missing']), ('INCOMPLETE', ['taux_change']))

    def test_stock_two_bases_one_retained_and_own_vs_third_party(self):
        s = self.client.post(f'{V}/stocks/', {'mission_site': str(self.ms.pk), 'name': 'Matières premières', 'quantity': '1200', 'unit_cost_visit': '3500', 'unit_cost_peak': '4200',
                                              'retained_basis': 'VISIT_DAY'}, format='json').data
        self.assertEqual((Decimal(s['calc']['visit_day']['value']), Decimal(s['calc']['peak']['value']), Decimal(s['calc']['value'])), (Decimal(4200000), Decimal(5040000), Decimal(4200000)))
        self.client.patch(f"{V}/stocks/{s['id']}/", {'retained_basis': 'PEAK'}, format='json')
        self.assertEqual(Decimal(self.cat('STOCK_OWN')['evaluated']), Decimal(5040000))           # une seule base retenue
        self.client.post(f'{V}/stocks/', {'mission_site': str(self.ms.pk), 'name': 'Marchandises clients', 'quantity': '10', 'unit_cost_visit': '1000', 'ownership': 'THIRD_PARTY'}, format='json')
        self.assertEqual(Decimal(self.cat('STOCK_THIRD')['evaluated']), Decimal(10000))           # biens de tiers distingués des stocks propres
        self.assertEqual(Decimal(self.cat('STOCK_OWN')['evaluated']), Decimal(5040000))

    def test_totals_and_available_subtotal(self):
        self.building()
        self.client.post(f'{V}/equipment/', {'mission_site': str(self.ms.pk), 'name': 'Incomplet', 'quantity': '2'}, format='json')
        t = self.capitals()['totals']
        self.assertEqual(Decimal(t['subtotal_available']), Decimal(205000000))                    # sous-total disponible
        self.assertIsNone(t['evaluated'])                                                          # total non évaluable tant qu'un poste est incomplet
        self.assertEqual(t['incomplete_categories'], ['EQUIPMENT'])


class ValidationTests(Base):
    def setUp(self):
        super().setUp()
        self.b = self.building()
        self.declare('BUILDING', '180000000', bases_comparable=True)

    def validate(self, user=None):
        if user:
            self.as_user(user)
        return self.client.post(f'{V}/capitals/BUILDING/validate/?mission_site={self.ms.pk}')

    def review(self):
        self.as_user(self.rev)
        r = self.client.patch(f'{V}/capitals/BUILDING/?mission_site={self.ms.pk}', {'is_reviewed': True}, format='json')
        assert r.status_code == 200, r.data

    def test_validated_value_needs_complete_reviewed_and_comparable(self):
        r = self.validate(self.rev)
        self.assertEqual((r.status_code, r.data['code']), (422, 'capital_not_validatable'))
        self.assertTrue(any('non revu' in b for b in r.data['blockers']))
        self.review()
        ok = self.validate()
        self.assertEqual(ok.status_code, 200, ok.data)
        c = next(x for x in ok.data['categories'] if x['category'] == 'BUILDING')
        self.assertEqual((Decimal(c['validated_value']), c['validated_formulas']), (Decimal(205000000), {'BUILDING_VALUE': 1}))
        self.assertTrue(AuditLog.objects.filter(action='VALIDATE', after__category='BUILDING').exists())

    def test_incomplete_inventory_can_never_become_a_validated_capital(self):
        self.client.patch(f"{V}/buildings/{self.b['id']}/", {'unit_rebuild_cost': None}, format='json')
        self.review()
        r = self.validate()
        self.assertEqual(r.status_code, 422)
        self.assertTrue(any('incomplète' in b for b in r.data['blockers']))
        self.assertEqual(CapitalReconciliation.objects.get(mission_site=self.ms, category='BUILDING').validated_value, None)

    def test_comparability_of_bases_is_required(self):
        self.declare('BUILDING', '180000000', bases_comparable=False)
        self.review()
        self.assertTrue(any('Comparabilité' in b for b in self.validate().data['blockers']))

    def test_engineer_cannot_review_or_validate(self):
        self.as_user(self.e1)
        self.assertEqual(self.client.patch(f'{V}/capitals/BUILDING/?mission_site={self.ms.pk}', {'is_reviewed': True}, format='json').status_code, 403)
        self.assertEqual(self.validate(self.e1).status_code, 403)
        self.assertEqual(self.validate(self.admin).status_code, 403)

    def test_editing_a_line_removes_the_validation(self):
        self.review()
        self.validate()
        self.as_user(self.e1)
        self.client.patch(f"{V}/buildings/{self.b['id']}/", {'unit_rebuild_cost': '210000'}, format='json')
        c = self.cat('BUILDING')
        self.assertEqual((c['validated_value'], c['is_reviewed']), (None, False))
        self.assertTrue(any('non revu' in b for b in c['blockers']))

    def test_validated_dossier_is_frozen(self):
        MissionSite.objects.filter(pk=self.ms.pk).update(status='VALIDATED')
        self.assertEqual(self.client.patch(f"{V}/buildings/{self.b['id']}/", {'name': 'x'}, format='json').data['code'], 'site_locked')


class DynamicFormulaTests(Base):
    """Le cabinet modifie une formule depuis l'interface : les calculs suivent, les valeurs déjà validées gardent leur version."""

    def test_formula_edit_changes_all_calculations_immediately_and_snapshots_keep_their_version(self):
        self.building()
        self.declare('BUILDING', '180000000', bases_comparable=True)
        self.as_user(self.rev)
        self.client.patch(f'{V}/capitals/BUILDING/?mission_site={self.ms.pk}', {'is_reviewed': True}, format='json')
        self.client.post(f'{V}/capitals/BUILDING/validate/?mission_site={self.ms.pk}')
        self.as_user(self.e1)
        self.edit_formula('BUILDING_VALUE', 'surface_retenue * cout_unitaire * 1.1 + couts_annexes',
                          [{'name': 'majoration 10 %', 'inputs': {'surface_retenue': 1000, 'cout_unitaire': 200000, 'couts_annexes': 5000000}, 'expected': '225000000'}])
        c = self.cat('BUILDING')
        self.assertEqual(Decimal(c['evaluated']), Decimal(225000000))                              # nouvelle formule appliquée aussitôt
        self.assertEqual(c['gap']['value'], '-45000000')
        self.assertEqual(c['gap']['version'], 1)                                                    # (CAPITAL_GAP n'a pas changé)
        self.assertEqual(Decimal(c['validated_value']), Decimal(205000000))                         # le capital validé reste celui validé…
        self.assertEqual(c['validated_formulas'], {'BUILDING_VALUE': 1})                            # …avec la version utilisée à l'époque
        self.assertTrue(c['stale'])                                                                 # et le signal « formule modifiée depuis la validation »
        self.assertEqual(self.client.get(f'{V}/buildings/', self.q()).data[0]['calc']['version'], 2)

    def test_parameter_driven_formula(self):
        self.building()
        self.as_user(self.admin)
        self.client.post('/api/v1/formulas/parameters/', {'code': 'p_coef_regional', 'label': 'Coefficient régional', 'value': '1.2'}, format='json')
        self.edit_formula('BUILDING_VALUE', '(surface_retenue * cout_unitaire + couts_annexes) * p_coef_regional',
                          [{'inputs': {'surface_retenue': 1000, 'cout_unitaire': 200000, 'couts_annexes': 5000000}, 'expected': '246000000'}])
        self.assertEqual(Decimal(self.cat('BUILDING')['evaluated']), Decimal(246000000))
        self.as_user(self.admin)
        self.client.patch(f"/api/v1/formulas/parameters/{self.client.get('/api/v1/formulas/parameters/').data[0]['id']}/", {'value': '1.5'}, format='json')
        self.as_user(self.e1)
        self.assertEqual(Decimal(self.cat('BUILDING')['evaluated']), Decimal(307500000))           # changer le paramètre suffit

    def test_broken_formula_never_crashes_the_page(self):
        from apps.formulas.infrastructure.models import FormulaVersion
        v = FormulaVersion.objects.filter(formula__code='BUILDING_VALUE').first()
        FormulaVersion.objects.filter(pk=v.pk).update(expression='surface_retenue / 0')   # corruption directe : la lecture reste sûre
        b = self.building()
        self.assertEqual(b['calc']['status'], 'ERROR')


class ScopeTests(Base):
    def test_other_engineer_and_admin(self):
        b = self.building()
        self.as_user(self.e2)
        self.assertEqual(self.client.get(f'{V}/buildings/', self.q()).status_code, 403)
        self.assertEqual(self.client.get(f"{V}/buildings/{b['id']}/").status_code, 403)
        self.assertEqual(self.client.get(f'{V}/capitals/', self.q()).status_code, 403)
        self.assertEqual(self.client.post(f'{V}/buildings/', {'mission_site': str(self.ms.pk), 'name': 'x'}, format='json').status_code, 403)
        self.as_user(self.admin)
        self.assertEqual(self.client.get(f'{V}/buildings/', self.q()).status_code, 200)
        self.assertEqual(self.client.post(f'{V}/buildings/', {'mission_site': str(self.ms.pk), 'name': 'x'}, format='json').status_code, 403)


class JsonPrecisionTests(Base):
    def test_decimals_are_rendered_as_exact_strings_never_floats(self):
        import json
        self.building(retained_surface_m2='1234567.8901', unit_rebuild_cost='99999999.9999', ancillary_costs='0')
        self.declare('BUILDING', '1')
        raw = self.client.get(f'{V}/capitals/', self.q())
        body = json.loads(raw.content)
        cat = next(c for c in body['categories'] if c['category'] == 'BUILDING')
        self.assertIsInstance(cat['evaluated'], str)
        self.assertIsInstance(cat['subtotal_available'], str)
        self.assertEqual(cat['evaluated'], str(Decimal('1234567.8901') * Decimal('99999999.9999')))   # aucune perte de précision
        self.assertIsInstance(body['totals']['subtotal_available'], str)
