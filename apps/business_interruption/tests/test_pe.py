from decimal import Decimal

from apps.accounts.models import AuditLog
from apps.inspections.tests.helpers import FieldBase
from apps.missions.infrastructure.models import SiteDependency

PE = '/api/v1/pe'


class Base(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def scenario(self, **kw):
        body = {'mission_site': str(self.ms.pk), 'kind': 'MAIN', 'name': 'Incendie atelier', 'event': 'Incendie du bâtiment de production', 'recovery_horizon_months': 3,
                'damage_buildings': '30000000', 'damage_equipment': '20000000', 'damage_stock_own': '5000000', 'third_party_goods': '1000000', 'extra_costs': '2000000',
                'salvage': '8000000', **kw}
        r = self.client.post(f'{PE}/scenarios/', body, format='json')
        assert r.status_code == 201, r.data
        return r.data

    def period(self, sc, **kw):
        body = {'label': 'Mois 1 à 3', 'start_date': '2027-01-01', 'end_date': '2027-03-31', 'expected_revenue': '100000000', 'residual_revenue': '40000000', 'margin_rate': '30',
                'fixed_charge_savings': '2000000', 'extra_costs': '3000000', 'source': 'Comptes 2026', 'rate_validated': True, **kw}
        r = self.client.post(f"{PE}/scenarios/{sc['id']}/periods/", body, format='json')
        assert r.status_code == 201, r.data
        return r.data

    def get(self, sc):
        return self.client.get(f"{PE}/scenarios/{sc['id']}/").data


class R06Tests(Base):
    def test_r06_period_and_total(self):
        sc = self.scenario()
        out = self.period(sc)
        rep = out['report']
        self.assertEqual(rep['periods'][0]['calc']['value'], '19000000')                          # (100 − 40) M × 30 % − 2 M + 3 M = 19 M
        self.assertEqual(rep['dm_nets']['value'], '50000000')                                       # 30+20+5+1+2−8
        self.assertEqual(rep['total']['value'], '69000000')                                         # 50 M + 19 M
        self.assertEqual((rep['complete_periods'], rep['partial'], rep['can_validate'], rep['months_covered']), (1, False, True, 3))

    def test_r06_a_missing_period_prevents_validation_of_the_total(self):
        sc = self.scenario(recovery_horizon_months=6)
        self.period(sc)                                                                              # ne couvre que 3 mois sur 6
        rep = self.get(sc)['report']
        self.assertTrue(rep['partial'])
        self.assertTrue(any('couvrent 3 mois pour un horizon de reprise de 6 mois' in b for b in rep['blockers']))
        self.as_user(self.rev)
        r = self.client.post(f"{PE}/scenarios/{sc['id']}/validate/")
        self.assertEqual((r.status_code, r.data['code']), (422, 'scenario_not_validatable'))
        self.period_by(sc, label='Mois 4 à 6', start_date='2027-04-01', end_date='2027-06-30')
        self.assertEqual(self.client.post(f"{PE}/scenarios/{sc['id']}/validate/").status_code, 200)

    def period_by(self, sc, **kw):
        return self.period(sc, **kw)

    def test_gap_between_periods_is_a_missing_period(self):
        sc = self.scenario(recovery_horizon_months=6)
        self.period(sc, label='T1', start_date='2027-01-01', end_date='2027-03-31')
        self.period(sc, label='T3', start_date='2027-05-01', end_date='2027-07-31')
        rep = self.get(sc)['report']
        self.assertEqual(rep['gaps'], [['2027-04-01', '2027-04-30']])
        self.assertTrue(any('Période manquante entre 01/04/2027 et 30/04/2027' in b for b in rep['blockers']))

    def test_overlap_is_flagged_and_excluded_from_the_total(self):
        sc = self.scenario(recovery_horizon_months=4)
        self.period(sc, label='A', start_date='2027-01-01', end_date='2027-02-28')
        self.period(sc, label='B', start_date='2027-02-15', end_date='2027-04-30')
        rep = self.get(sc)['report']
        self.assertTrue(all(any('Chevauchement' in i for i in p['issues']) for p in rep['periods']))
        self.assertEqual(rep['complete_periods'], 0)

    def test_incomplete_period_is_to_complete_and_blocks_the_total(self):
        sc = self.scenario()
        self.period(sc, margin_rate=None)
        rep = self.get(sc)['report']
        p = rep['periods'][0]
        self.assertEqual((p['calc']['status'], p['calc']['missing'], p['complete']), ('INCOMPLETE', ['taux_marge'], False))
        self.assertEqual((Decimal(rep['pe_total']), rep['partial']), (Decimal(0), True))
        self.assertTrue(any('incomplète' in b for b in rep['blockers']))

    def test_period_needs_dates_validated_rate_and_source(self):
        sc = self.scenario()
        self.period(sc, start_date=None, end_date=None, rate_validated=False, source='')
        issues = self.get(sc)['report']['periods'][0]['issues']
        self.assertEqual(len(issues), 3)
        self.assertTrue(any('Dates' in i for i in issues) and any('non validé' in i for i in issues) and any('Source' in i for i in issues))

    def test_savings_cannot_exceed_the_margin_loss(self):
        sc = self.scenario()
        self.period(sc, fixed_charge_savings='20000000')                                           # perte de marge = 18 M
        c = self.get(sc)['report']['periods'][0]['calc']
        self.assertEqual(c['status'], 'BLOCKED')
        self.assertIn('perte de marge', c['message'])

    def test_missing_damage_inputs_make_the_scenario_incomplete(self):
        sc = self.scenario(damage_buildings=None)
        self.period(sc)
        rep = self.get(sc)['report']
        self.assertEqual((rep['dm_nets']['status'], rep['total']), ('INCOMPLETE', None))
        self.assertFalse(rep['can_validate'])

    def test_validation_snapshots_total_and_formula_versions_and_editing_resets_it(self):
        sc = self.scenario()
        p = self.period(sc)
        self.as_user(self.rev)
        ok = self.client.post(f"{PE}/scenarios/{sc['id']}/validate/")
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual((ok.data['is_validated'], Decimal(ok.data['validated_total']), ok.data['validated_formulas']),
                         (True, Decimal(69000000), {'PE_PERIOD': 1, 'SCENARIO_NET_DAMAGE': 1, 'SCENARIO_TOTAL': 1}))
        self.assertTrue(AuditLog.objects.filter(action='VALIDATE', after__total='69000000').exists())
        self.as_user(self.e1)
        self.client.patch(f"{PE}/periods/{p['report']['periods'][0]['id']}/", {'residual_revenue': '50000000'}, format='json')
        again = self.get(sc)
        self.assertEqual((again['is_validated'], again['validated_total']), (False, None))

    def test_engineer_cannot_validate_and_scope(self):
        sc = self.scenario()
        self.period(sc)
        self.assertEqual(self.client.post(f"{PE}/scenarios/{sc['id']}/validate/").status_code, 403)
        self.as_user(self.e2)
        self.assertEqual(self.client.get(f"{PE}/scenarios/{sc['id']}/").status_code, 403)
        self.assertEqual(self.client.get(f'{PE}/scenarios/', {'mission_site': str(self.ms.pk)}).status_code, 403)


class DynamicTests(Base):
    def test_editing_the_pe_formula_changes_the_scenario_total(self):
        sc = self.scenario()
        self.period(sc)
        self.as_user(self.admin)
        r = self.client.post('/api/v1/formulas/formulas/PE_PERIOD/versions/', {
            'expression': '(ca_attendu - ca_residuel) * taux_marge / 100 - economies_charges_fixes + frais_supplementaires * 2',
            'test_cases': [{'inputs': {'ca_attendu': 100000000, 'ca_residuel': 40000000, 'taux_marge': 30, 'economies_charges_fixes': 2000000, 'frais_supplementaires': 3000000}, 'expected': '22000000'}],
            'comment': 'Frais supplémentaires comptés double (test)'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.as_user(self.e1)
        rep = self.get(sc)['report']
        self.assertEqual((rep['periods'][0]['calc']['value'], rep['periods'][0]['calc']['version'], rep['total']['value']), ('22000000', 2, '72000000'))


class MarginTests(Base):
    def put(self, **kw):
        return self.client.post(f'{PE}/margin/', {'mission_site': str(self.ms.pk), **kw}, format='json')

    def test_margin_and_rate(self):
        r = self.put(ca_reference='500000000', charges_deductibles='320000000', adjustments='10000000', adjustments_doc='Charge exceptionnelle 2026')
        self.assertEqual(r.data['report']['margin']['value'], '190000000')
        self.assertEqual(r.data['report']['rate']['status'], 'BLOCKED')                           # base non validée : pas de taux
        self.as_user(self.e1)
        self.assertEqual(self.put(base_validated=True).status_code, 403)                          # la validation de la base appartient au relecteur
        self.as_user(self.rev)
        ok = self.put(base_validated=True)
        self.assertEqual((ok.data['report']['rate']['value'], ok.data['report']['rate']['display']), ('38', '38.00'))
        self.as_user(self.e1)
        again = self.put(ca_reference='480000000')
        self.assertFalse(again.data['base_validated'])                                              # base modifiée : à revalider
        self.assertEqual(again.data['report']['rate']['status'], 'BLOCKED')

    def test_margin_must_stay_between_zero_and_turnover(self):
        self.as_user(self.rev)
        r = self.put(ca_reference='100000000', charges_deductibles='150000000', base_validated=True)
        self.assertEqual(r.data['report']['margin']['value'], '-50000000')
        self.assertEqual(r.data['report']['rate']['status'], 'BLOCKED')
        self.assertIn('comprise entre zéro et le CA', r.data['report']['rate']['message'])

    def test_empty_margin(self):
        self.assertIsNone(self.client.get(f'{PE}/margin/', {'mission_site': str(self.ms.pk)}).data['report']['margin'])


class CommonScenarioTests(Base):
    def common(self, **kw):
        self.as_user(self.rev)
        body = {'mission': str(self.mission.pk), 'kind': 'COMMON', 'name': 'Inondation de la zone industrielle', 'recovery_horizon_months': 3, 'damage_buildings': '10',
                'damage_equipment': '10', 'damage_stock_own': '10', **kw}
        return self.client.post(f'{PE}/scenarios/', body, format='json')

    def test_common_scenario_needs_event_perimeter_and_dependency_assumptions(self):
        r = self.common()
        self.assertEqual(r.status_code, 201, r.data)
        blockers = r.data['report']['blockers']
        self.assertTrue(any('Événement' in b for b in blockers) and any('au moins deux sites' in b for b in blockers) and any('dépendance' in b.lower() for b in blockers))
        sid = r.data['id']
        self.client.patch(f'{PE}/scenarios/{sid}/', {'event': 'Crue de la lagune', 'sites': [str(self.ms.pk), str(self.other.pk)], 'dependency_assumptions': 'Le site B dépend du site A'}, format='json')
        rep = self.client.get(f'{PE}/scenarios/{sid}/').data['report']
        self.assertTrue(any('Aucune dépendance déclarée' in b for b in rep['blockers']))           # la dépendance doit exister dans la mission
        SiteDependency.objects.create(mission=self.mission, from_site=self.other.site, to_site=self.ms.site, kind='Approvisionnement')
        rep = self.client.get(f'{PE}/scenarios/{sid}/').data['report']
        self.assertFalse(any('dépendance' in b.lower() or 'Événement' in b or 'deux sites' in b for b in rep['blockers']))

    def test_common_scenario_is_never_exposed_to_engineers_and_alternatives_stay_individual(self):
        sid = self.common().data['id']
        self.as_user(self.e1)
        self.assertEqual(self.client.get(f'{PE}/scenarios/{sid}/').status_code, 403)
        self.assertEqual(self.client.get(f'{PE}/scenarios/', {'mission': str(self.mission.pk)}).status_code, 403)
        self.assertEqual(self.client.post(f'{PE}/scenarios/', {'mission': str(self.mission.pk), 'kind': 'COMMON', 'name': 'x'}, format='json').status_code, 403)
        alt = self.scenario(kind='ALTERNATIVE', name='Scénario alternatif : inondation')
        self.assertEqual(self.client.get(f'{PE}/scenarios/', {'mission_site': str(self.ms.pk)}).data[0]['kind'], 'ALTERNATIVE')
        self.assertEqual(alt['kind'], 'ALTERNATIVE')

    def test_perimeter_sites_must_belong_to_the_mission(self):
        from apps.directory.infrastructure.models import Organization
        from datetime import date
        from apps.missions.application.use_cases import AddSiteToMissionUseCase, CreateMissionUseCase
        from apps.directory.infrastructure.models import Site
        org = Organization.objects.create(name='Autre')
        m2 = CreateMissionUseCase().execute(object='M2', mandant=org, insured=org, start_date=date(2027, 5, 1), end_date=date(2027, 6, 1), manager=self.rev)
        foreign = AddSiteToMissionUseCase().execute(m2, site=Site.objects.create(name='Z', permanent_code='S-Z'))
        sid = self.common().data['id']
        r = self.client.patch(f'{PE}/scenarios/{sid}/', {'sites': [str(self.ms.pk), str(foreign.pk)]}, format='json')
        self.assertEqual(r.data['code'], 'site_other_mission')
