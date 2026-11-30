from apps.inspections.tests.helpers import FieldBase

W = '/api/v1/protection/water/'


class WaterTests(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def add(self, **kw):
        r = self.client.post(W, {'mission_site': str(self.ms.pk), 'measure_point': 'Bassin incendie nord', 'usable_volume_m3': '300', 'flow_m3h': '120', 'limits': 'Débit relevé au poteau 2 seulement',
                                 'instrument_ref': 'DEBITMETRE-17', **kw}, format='json')
        assert r.status_code == 201, r.data
        return r.data

    def test_autonomy_is_60_times_volume_over_flow_with_measure_point_and_limits(self):
        c = self.add()['calc']
        self.assertEqual((c['status'], c['value'], c['display'], c['unit']), ('OK', '150', '150.0', 'min'))
        self.assertEqual((c['measure_point'], c['limits']), ('Bassin incendie nord', 'Débit relevé au poteau 2 seulement'))

    def test_zero_or_absent_flow_blocks_the_calculation(self):
        z = self.add(flow_m3h='0')['calc']
        self.assertEqual((z['status'], z['value']), ('BLOCKED', None))
        self.assertIn('strictement positif', z['message'])
        a = self.add(flow_m3h=None)['calc']
        self.assertEqual((a['status'], a['missing']), ('INCOMPLETE', ['debit']))

    def test_formula_is_editable_from_the_ui_and_applies_immediately(self):
        o = self.add()
        self.as_user(self.admin)
        r = self.client.post('/api/v1/formulas/formulas/WATER_AUTONOMY/versions/', {'expression': '60 * volume_utile * 0.8 / debit',
                             'test_cases': [{'inputs': {'volume_utile': 300, 'debit': 120}, 'expected': '120'}], 'comment': 'Coefficient de sécurité 0,8'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.as_user(self.e1)
        got = self.client.get(W, {'mission_site': str(self.ms.pk)}).data[0]
        self.assertEqual((got['id'], got['calc']['value'], got['calc']['version']), (o['id'], '120', 2))

    def test_scope(self):
        o = self.add()
        self.as_user(self.e2)
        self.assertEqual(self.client.get(W, {'mission_site': str(self.ms.pk)}).status_code, 403)
        self.assertEqual(self.client.patch(f"{W}{o['id']}/", {'flow_m3h': '1'}, format='json').status_code, 403)
        self.as_user(self.admin)
        self.assertEqual(self.client.get(W, {'mission_site': str(self.ms.pk)}).status_code, 200)
        self.assertEqual(self.client.delete(f"{W}{o['id']}/").status_code, 403)
        self.as_user(self.e1)
        self.assertEqual(self.client.delete(f"{W}{o['id']}/").status_code, 204)
