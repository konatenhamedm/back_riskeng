from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.reporting.tests.helpers import ReportBase

Q = '/api/v1/quality'


class Base(ReportBase):
    def dash(self, **p):
        r = self.client.get(f'{Q}/dashboard/', p)
        assert r.status_code == 200, r.data
        return r.data

    def drill(self, indicator, **p):
        r = self.client.get(f'{Q}/drilldown/', {'indicator': indicator, **p})
        assert r.status_code == 200, r.data
        return r.data

    def setUp(self):
        super().setUp()
        self.fill(self.sites[0])
        self.fill(self.sites[1])
        self.as_user(self.rev)


class ControlsIndicatorsTests(Base):
    def test_documented_on_applicable_with_numerator_and_denominator(self):
        d = self.dash()
        c = d['controls']
        # par site : INC-01 documenté (photo), INC-02 « Insuffisant » sans preuve (incomplet), ELE-01 non vérifié
        self.assertEqual((c['numerator'], c['denominator'], c['documented'], c['applicable']), (2, 6, 2, 6))
        self.assertEqual((c['pending'], c['incomplete'], c['na_justified'], c['na_anomaly'], c['total']), (2, 2, 0, 0, 6))
        self.assertEqual(c['rate'], 33.33)
        self.assertEqual(c['ratings'], {'NOT_VERIFIED': 2, 'SATISFACTORY': 2, 'TO_IMPROVE': 0, 'INSUFFICIENT': 2, 'NOT_APPLICABLE': 0})
        self.assertEqual(d['scope']['sites'], 2)

    def test_group_rate_uses_cumulated_counts_not_an_average_of_rates(self):
        self.as_user(self.e1)
        cs = {x['code']: x for x in self.controls(self.sites[0])}
        self.patch(cs['ELE-01'], rating='NOT_APPLICABLE', na_reason='Pas de tableau électrique')          # site 0 : 1/2 applicables
        self.as_user(self.rev)
        d = self.dash()
        by = {s['site']: s for s in d['by_site']}
        s0, s1 = by[self.sites[0].site.name], by[self.sites[1].site.name]
        self.assertEqual((s0['numerator'], s0['denominator']), (1, 2))
        self.assertEqual((s1['numerator'], s1['denominator']), (1, 3))
        g = d['group_rate']
        self.assertEqual((g['numerator'], g['denominator'], g['rate']), (2, 5, 40.0))                       # 2/5, pas (50 % + 33 %) / 2 = 41,67 %
        self.assertEqual(g['method'], 'effectifs cumulés')
        self.assertEqual(d['controls']['na_justified'], 1)

    def test_every_indicator_opens_exactly_the_lines_that_compose_it(self):
        d = self.dash()
        c = d['controls']
        for key, expected in (('documented', c['documented']), ('pending', c['pending']), ('incomplete', c['incomplete']), ('applicable', c['applicable']), ('na_justified', c['na_justified'])):
            r = self.drill(f'controls.{key}')
            self.assertEqual((r['count'], len(r['rows'])), (expected, expected), key)
        r = self.drill('controls.rating:INSUFFICIENT')
        self.assertEqual({x['code'] for x in r['rows']}, {'INC-02'})
        self.assertEqual(r['count'], d['controls']['ratings']['INSUFFICIENT'])
        row = self.drill('controls.documented')['rows'][0]
        for k in ('id', 'site_id', 'site', 'code', 'question', 'rating_label', 'status_label', 'engineer'):
            self.assertIn(k, row)                                                                          # de quoi ouvrir la fiche
        self.assertEqual(self.drill('controls.nimporte')['rows'] if False else None, None)
        self.assertEqual(self.client.get(f'{Q}/drilldown/', {'indicator': 'controls.nimporte'}).status_code, 400)
        theme = d['by_theme'][0]
        self.assertEqual(self.drill(f"controls.theme:{theme['theme_id']}")['count'], theme['denominator'])

    def test_by_theme_and_by_engineer_tables(self):
        d = self.dash()
        inc = next(t for t in d['by_theme'] if t['theme'] == 'Incendie')
        self.assertEqual((inc['numerator'], inc['denominator']), (2, 4))
        eng = {e['engineer']: e for e in d['by_engineer']}
        self.assertEqual({k: (v['numerator'], v['denominator']) for k, v in eng.items()}, {'e1 T': (1, 3), 'e2 T': (1, 3)})


class FiltersTests(Base):
    def test_engineer_theme_priority_status_and_date_filters(self):
        e1 = self.dash(engineer=self.e1.pk)
        self.assertEqual((e1['scope']['sites'], e1['controls']['total']), (1, 3))
        self.assertEqual(e1['by_site'][0]['site'], self.sites[0].site.name)
        theme = next(t for t in self.dash()['by_theme'] if t['theme'] == 'Électricité')['theme_id']
        self.assertEqual(self.dash(theme=theme)['controls']['total'], 2)
        p2 = self.dash(priority='P2')
        self.assertEqual((p2['controls']['total'], p2['actions']['total']), (2, 2))                          # contrôles ET actions P2
        self.assertEqual(self.dash(control_status='PENDING')['controls']['total'], 2)
        self.assertEqual(self.dash(date_from='2026-01-01', date_to='2099-12-31')['controls']['total'], 4)    # les non appréciés n'ont pas de date
        self.assertEqual(self.dash(date_from='2099-01-01')['controls']['total'], 0)
        self.assertEqual(self.dash(action_status='CLOSED_VERIFIED')['actions']['total'], 0)

    def test_invalid_parameters_are_rejected(self):
        for p in ({'scope': 'monde'}, {'priority': 'P9'}, {'date_from': 'hier'}, {'engineer': 'abc'}, {'scope': 'mission'}, {'scope': 'site'}):
            self.assertEqual(self.client.get(f'{Q}/dashboard/', p).status_code, 400, p)


class ScopeAndPermissionsTests(Base):
    def test_each_profile_only_sees_its_perimeter(self):
        self.as_user(self.e1)
        d = self.dash()
        self.assertEqual((d['scope']['sites'], d['controls']['total']), (1, 3))                              # « vue cabinet » d'un ingénieur = ses dossiers
        self.assertEqual(self.client.get(f'{Q}/dashboard/', {'scope': 'site', 'mission_site': str(self.sites[1].pk)}).status_code, 403)
        self.assertEqual(self.dash(scope='mission', mission=str(self.mission.pk))['scope']['sites'], 1)      # mission : seulement son dossier
        self.as_user(self.admin)
        self.assertEqual(self.dash()['scope']['sites'], 2)
        from apps.inspections.tests.helpers import mk
        from apps.common.roles import Role
        other = mk('rev9@r.test', Role.REVIEWER)
        self.as_user(other)
        self.assertEqual(self.dash()['scope']['sites'], 0)
        self.assertEqual(self.client.get(f'{Q}/dashboard/', {'scope': 'mission', 'mission': str(self.mission.pk)}).status_code, 403)
        self.assertEqual(self.client.get(f'{Q}/drilldown/', {'indicator': 'controls.documented', 'scope': 'site', 'mission_site': str(self.sites[0].pk)}).status_code, 403)
        self.assertEqual(self.client.get(f'{Q}/anomalies/', {'scope': 'mission', 'mission': str(self.mission.pk)}).status_code, 403)

    def test_site_scope(self):
        d = self.dash(scope='site', mission_site=str(self.sites[0].pk))
        self.assertEqual((d['scope']['sites'], d['controls']['total']), (1, 3))


class ActionsIndicatorsTests(Base):
    def test_budget_counted_once_and_missing_budget_flagged(self):
        self.as_user(self.e1)
        cs = {x['code']: x for x in self.controls(self.sites[0])}
        self.patch(cs['INC-01'], rating='TO_IMPROVE', priority='P3', verification_mode='DIRECT_OBSERVATION', finding='x')
        acts = self.client.get('/api/v1/actions/', {'mission_site': str(self.sites[0].pk)}).data['results']
        self.client.patch(f"/api/v1/actions/{acts[0]['id']}/", {'controls': [cs['INC-01']['id'], cs['INC-02']['id']]}, format='json')   # une action, deux constats
        self.client.post('/api/v1/actions/', {'mission_site': str(self.sites[0].pk), 'expected_result': 'Sans budget', 'priority': 'P4'}, format='json')
        self.as_user(self.rev)
        a = self.dash()['actions']
        self.assertEqual(Decimal(a['budget']), Decimal(1_500_000))                                            # 750 000 × 2 sites ; l'action à deux constats compte une fois
        self.assertEqual((a['total'], a['active'], a['budget_missing']), (3, 3, 1))

    def test_overdue_closures_before_and_after_the_visit_are_distinguished(self):
        self.as_user(self.rev)
        acts = {str(x['mission_site']): x for x in self.client.get('/api/v1/actions/', {'page_size': 50}).data['results']}
        self.as_user(self.e1)
        ev0 = self.client.get('/api/v1/evidence/', {'mission_site': str(self.sites[0].pk)}).data[0]
        self.as_user(self.e2)
        ev1 = self.client.get('/api/v1/evidence/', {'mission_site': str(self.sites[1].pk)}).data[0]
        self.as_user(self.rev)
        self.client.post(f"/api/v1/actions/{acts[str(self.sites[0].pk)]['id']}/close/", {'evidence': ev0['id'], 'closed_on': '2027-01-20'}, format='json')   # le jour de la visite
        self.client.post(f"/api/v1/actions/{acts[str(self.sites[1].pk)]['id']}/close/", {'evidence': ev1['id'], 'closed_on': '2027-03-10'}, format='json')   # après la visite
        d = self.dash()
        self.assertEqual(d['visit_vs_closure'], {'findings_at_visit': 2, 'closures_at_visit': 1, 'closures_after_visit': 1})
        self.assertEqual(self.drill('actions.closed_after_visit')['count'], 1)
        self.assertEqual(self.drill('actions.closed_at_visit')['count'], 1)
        self.assertEqual(d['actions']['by_status']['CLOSED_VERIFIED'], 2)

    def test_overdue_at_the_follow_up_date_and_drilldown(self):
        self.assertEqual(self.dash(as_of='2026-12-01')['actions']['overdue'], 0)
        late = self.dash(as_of='2099-01-01')['actions']
        self.assertEqual((late['overdue'], late['overdue_on_target_basis']), (2, 2))
        r = self.drill('actions.overdue', as_of='2099-01-01')
        self.assertEqual((r['count'], r['rows'][0]['overdue'], r['rows'][0]['due_basis']), (2, True, 'TARGET'))
        self.assertEqual(self.drill('actions.priority:P2')['count'], 2)
        self.assertEqual(self.drill('actions.status:OPEN')['count'], self.dash()['actions']['by_status']['OPEN'])


class CapitalsAndScenariosTests(Base):
    def test_capitals_aggregated_with_gap_and_incomplete_sites_flagged(self):
        d = self.dash()
        b = next(c for c in d['capitals']['categories'] if c['category'] == 'BUILDING')
        self.assertEqual((Decimal(b['declared']), Decimal(b['evaluated']), b['gap']['display'], b['gap_pct']['display']), (Decimal(360_000_000), Decimal(410_000_000), '-50000000', '-12.20'))
        self.assertTrue(b['complete'])
        self.as_user(self.e2)
        bid = self.client.get('/api/v1/valuation/buildings/', {'mission_site': str(self.sites[1].pk)}).data[0]['id']
        self.client.patch(f'/api/v1/valuation/buildings/{bid}/', {'unit_rebuild_cost': None}, format='json')
        self.as_user(self.rev)
        b = next(c for c in self.dash()['capitals']['categories'] if c['category'] == 'BUILDING')
        self.assertEqual((b['complete'], b['sites_incomplete'], b['sites_complete']), (False, [self.sites[1].site.name], 1))
        self.assertEqual(Decimal(b['evaluated']), Decimal(205_000_000))                                      # le cumul ne retient que les sites complets
        self.assertEqual(self.drill('capitals.BUILDING')['count'], 2)

    def test_scenarios_dm_and_pe(self):
        self.as_user(self.e1)
        sc = self.client.post('/api/v1/pe/scenarios/', {'mission_site': str(self.sites[0].pk), 'kind': 'MAIN', 'name': 'Incendie atelier', 'recovery_horizon_months': 3, 'damage_buildings': '30000000',
                                                        'damage_equipment': '20000000', 'damage_stock_own': '5000000', 'third_party_goods': '1000000', 'extra_costs': '2000000', 'salvage': '8000000'}, format='json').data
        self.client.post(f"/api/v1/pe/scenarios/{sc['id']}/periods/", {'label': 'T1', 'start_date': '2027-01-01', 'end_date': '2027-03-31', 'expected_revenue': '100000000', 'residual_revenue': '40000000',
                                                                        'margin_rate': '30', 'fixed_charge_savings': '2000000', 'extra_costs': '3000000', 'source': 'Comptes', 'rate_validated': True}, format='json')
        self.as_user(self.rev)
        s = self.dash()['scenarios'][0]
        self.assertEqual((s['dm_nets'], Decimal(s['pe_total']), s['total'], s['validated']), ('50000000', Decimal(19_000_000), '69000000', False))
        self.assertEqual(self.drill('scenarios')['count'], 1)


class AnomaliesTests(Base):
    def test_quality_anomalies_by_type_and_severity_with_links(self):
        self.as_user(self.e1)
        cs = {x['code']: x for x in self.controls(self.sites[0])}
        self.patch(cs['ELE-01'], rating='NOT_APPLICABLE')                                                    # N/A sans motif
        r = self.patch(cs['INC-01'], rating='INSUFFICIENT', priority='P1')
        acts = self.client.post('/api/v1/actions/', {'mission_site': str(self.sites[0].pk), 'expected_result': 'Détection P1', 'controls': [cs['INC-01']['id']]}, format='json')   # P1 non consignée
        self.assertEqual(acts.status_code, 201)
        self.as_user(self.e2)
        c2 = {x['code']: x for x in self.controls(self.sites[1])}
        self.patch(c2['ELE-01'], rating='INSUFFICIENT', priority='P2', verification_mode='DOCUMENTED_TEST', finding='x')   # insuffisant sans action
        self.as_user(self.rev)
        a = self.client.get(f'{Q}/anomalies/', {'as_of': '2099-01-01'}).data
        t = {x['code']: x for x in a['types']}
        self.assertEqual(t['NA_WITHOUT_REASON']['count'], 1)
        self.assertEqual(t['RATED_WITHOUT_ACTION']['count'], 1)
        self.assertEqual(t['RATED_WITHOUT_ACTION']['rows'][0]['site'], self.sites[1].site.name)
        self.assertEqual(t['P1_NOT_CONSIGNED']['count'], 1)
        self.assertGreaterEqual(t['OVERDUE_ACTION']['count'], 2)
        self.assertEqual(t['CAPITAL_INCOMPLETE']['count'], 0)
        self.assertEqual({x['link']['type'] for x in t['NA_WITHOUT_REASON']['rows']}, {'control'})
        self.assertEqual(t['P1_NOT_CONSIGNED']['rows'][0]['link']['type'], 'action')
        self.assertEqual(a['total'], sum(x['count'] for x in a['types']))
        self.assertEqual(sum(a['by_severity'].values()), a['total'])
        self.assertEqual(t['NA_WITHOUT_REASON']['severity'], 'high')
        # un engineer ne voit que ses anomalies
        self.as_user(self.e2)
        mine = {x['code']: x['count'] for x in self.client.get(f'{Q}/anomalies/').data['types']}
        self.assertEqual((mine['NA_WITHOUT_REASON'], mine['RATED_WITHOUT_ACTION']), (0, 1))

    def test_validated_dossier_with_unvalidated_capital_and_unverified_controls(self):
        self.validate(self.sites[0])
        self.as_user(self.rev)
        t = {x['code']: x for x in self.client.get(f'{Q}/anomalies/', {'scope': 'site', 'mission_site': str(self.sites[0].pk)}).data['types']}
        self.assertEqual(t['CAPITAL_NOT_VALIDATED']['count'], 1)
        self.assertEqual(t['NOT_VERIFIED_AT_SUBMISSION']['count'], 1)                                        # ELE-01 jamais vérifié alors que le dossier est validé
        self.assertEqual(t['CAPITAL_NOT_VALIDATED']['rows'][0]['link']['type'], 'calcs')

    def test_capital_incomplete_and_declared_missing(self):
        self.as_user(self.e1)
        self.client.post('/api/v1/valuation/equipment/', {'mission_site': str(self.sites[0].pk), 'name': 'Sans prix', 'quantity': '2'}, format='json')
        self.client.post('/api/v1/valuation/stocks/', {'mission_site': str(self.sites[0].pk), 'name': 'Stock', 'quantity': '1', 'unit_cost_visit': '10'}, format='json')
        self.as_user(self.rev)
        t = {x['code']: x for x in self.client.get(f'{Q}/anomalies/', {'scope': 'site', 'mission_site': str(self.sites[0].pk)}).data['types']}
        self.assertEqual(t['CAPITAL_INCOMPLETE']['count'], 1)
        self.assertEqual(t['CAPITAL_DECLARED_MISSING']['count'], 1)                                          # stock chiffré mais jamais déclaré


class PerformanceTests(Base):
    def test_dashboard_scales_without_a_query_per_control(self):
        self.more_sites(3)
        for ms in self.sites[2:]:
            self.fill(ms)
        self.as_user(self.rev)
        with CaptureQueriesContext(connection) as ctx:
            d = self.dash()
        self.assertEqual(d['scope']['sites'], 5)
        self.assertLess(len(ctx), 300, f'{len(ctx)} requêtes pour 5 sites')
