from decimal import Decimal

from apps.inspections.infrastructure.models import Control
from apps.missions.infrastructure.models import MissionSite

from .helpers import FieldBase


class GenerationTests(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def test_controls_generated_not_verified_at_visit_start(self):
        cs = self.controls()
        self.assertEqual([c['code'] for c in cs], ['INC-01', 'INC-02', 'ELE-01'])
        self.assertTrue(all(c['rating'] == 'NOT_VERIFIED' and c['version'] == 1 for c in cs))
        self.assertEqual(Control.objects.filter(mission_site=self.ms).count(), 3)

    def test_generation_is_idempotent(self):
        from apps.inspections.application.use_cases import generate_controls
        self.assertEqual(generate_controls(MissionSite.objects.get(pk=self.ms.pk)), 0)
        self.assertEqual(Control.objects.filter(mission_site=self.ms).count(), 3)


class EditingTests(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def test_assigned_engineer_edits_and_gets_defaults(self):
        c = self.control('INC-01')
        r = self.patch(c, rating='SATISFACTORY', verification_mode='DIRECT_OBSERVATION', finding='Centrale conforme')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['version'], 2)
        self.assertEqual(r.data['engineer_name'], 'e1 T')  # auteur renseigné automatiquement
        self.assertIsNotNone(r.data['assessed_on'])      # date du jour par défaut
        self.assertEqual(r.data['completeness']['missing'], [{'code': 'evidence', 'label': 'Preuve référencée'}])

    def test_other_engineer_admin_and_stranger_cannot_edit(self):
        c = self.control('INC-01')
        for user, code in ((self.e2, 403), (self.admin, 403)):
            self.as_user(user)
            r = self.client.patch(f"/api/v1/inspection/controls/{c['id']}/", {'version': 1, 'rating': 'SATISFACTORY'}, format='json')
            self.assertEqual(r.status_code, 403, (user.email, r.data))
        self.assertEqual(Control.objects.get(pk=c['id']).rating, 'NOT_VERIFIED')

    def test_other_engineer_cannot_even_read_the_dossier(self):
        self.as_user(self.e2)
        r = self.client.get('/api/v1/inspection/controls/', {'mission_site': str(self.ms.pk)})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/inspection/controls/{self.control('INC-01', self.other)['id']}/").status_code, 200)

    def test_mode_must_be_allowed_for_the_question(self):
        c = self.control('ELE-01')
        self.assertEqual(self.patch(c, verification_mode='DIRECT_OBSERVATION').data['code'], 'mode_not_allowed')

    def test_locked_once_submitted(self):
        self.client.post(f'/api/v1/mission-sites/{self.ms.pk}/transition/', {'target': 'SUBMITTED'}, format='json')
        self.assertEqual(self.patch(self.control('INC-01'), rating='SATISFACTORY').data['code'], 'site_locked')

    def test_r04_na_without_reason_is_an_anomaly_then_justified(self):
        c = self.control('INC-02')
        r = self.patch(c, rating='NOT_APPLICABLE')
        self.assertEqual(r.data['completeness']['status'], 'NA_ANOMALY')
        chk = self.client.get('/api/v1/inspection/controls/submission-check/', {'mission_site': str(self.ms.pk)}).data
        self.assertEqual([i['code'] for i in chk['issues']], ['INC-02'])
        self.assertEqual(chk['issues'][0]['missing'][0]['code'], 'na_reason')
        r2 = self.patch(r.data, na_reason='Aucun extincteur portatif : sprinkler seul')
        self.assertEqual(r2.data['completeness']['status'], 'NA_JUSTIFIED')

    def test_r04_insufficient_without_action_stays_to_treat(self):
        c = self.control('INC-01')
        self.patch(c, rating='INSUFFICIENT', verification_mode='DIRECT_OBSERVATION', finding='Détecteurs hors service', priority='P1')
        self.upload([c['id']])
        got = self.control('INC-01')
        self.assertEqual(got['completeness']['status'], 'INCOMPLETE')
        self.assertEqual([m['code'] for m in got['completeness']['missing']], ['action'])

    def test_filter_by_status_and_theme(self):
        self.patch(self.control('INC-01'), rating='SATISFACTORY')
        self.assertEqual({c['code'] for c in self.controls(status='PENDING')}, {'INC-02', 'ELE-01'})
        self.assertEqual({c['code'] for c in self.controls(status='INCOMPLETE')}, {'INC-01'})
        theme = self.control('ELE-01')['theme']
        self.assertEqual([c['code'] for c in self.controls(theme=theme)], ['ELE-01'])


class ConcurrencyAndIdempotencyTests(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def test_concurrent_modification_returns_409_with_current_state(self):
        c = self.control('INC-01')
        self.assertEqual(self.patch(c, finding='Version téléphone').status_code, 200)
        r = self.patch(c, finding='Version tablette')  # même version de départ que la précédente
        self.assertEqual((r.status_code, r.data['code']), (409, 'concurrent_modification'))
        self.assertEqual(r.data['current']['finding'], 'Version téléphone')
        self.assertEqual(r.data['current_version'], 2)
        resolved = self.client.patch(f"/api/v1/inspection/controls/{c['id']}/", {'version': 2, 'finding': 'Arbitrage : tablette'}, format='json')
        self.assertEqual((resolved.status_code, resolved.data['version']), (200, 3))

    def test_replayed_patch_with_same_mutation_id_applies_once(self):
        import uuid
        c = self.control('INC-01')
        key = str(uuid.uuid4())
        body = {'version': c['version'], 'finding': 'Constat'}
        url = f"/api/v1/inspection/controls/{c['id']}/"
        r1 = self.client.patch(url, body, format='json', HTTP_X_CLIENT_MUTATION=key)
        r2 = self.client.patch(url, body, format='json', HTTP_X_CLIENT_MUTATION=key)  # nouvel envoi après coupure
        self.assertEqual((r1.status_code, r2.status_code), (200, 200))
        self.assertEqual(r2['X-Replayed'], 'true')
        self.assertEqual(Control.objects.get(pk=c['id']).version, 2)  # appliqué une seule fois, pas de faux conflit
        self.assertEqual(r1.json(), r2.json())

    def test_invalid_mutation_id_rejected(self):
        c = self.control('INC-01')
        r = self.client.patch(f"/api/v1/inspection/controls/{c['id']}/", {'version': 1}, format='json', HTTP_X_CLIENT_MUTATION='pas-un-uuid')
        self.assertEqual(r.status_code, 400)


class MeasurementAndZoneTests(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def test_documented_test_requires_measurement_unit_instrument_and_zero_counts(self):
        c = self.control('ELE-01')
        self.patch(c, rating='SATISFACTORY', verification_mode='DOCUMENTED_TEST', finding='Essai réalisé')
        self.upload([c['id']])
        self.assertEqual([m['code'] for m in self.control('ELE-01')['completeness']['missing']], ['measurement'])
        r = self.client.post(f"/api/v1/inspection/controls/{c['id']}/measurements/", {'label': 'Température', 'required_value': '70', 'measured_value': '0', 'unit': '°C'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual([m['code'] for m in self.control('ELE-01')['completeness']['missing']], ['measurement'])  # instrument manquant
        self.client.patch(f"/api/v1/inspection/measurements/{r.data['id']}/", {'instrument_ref': 'THERMO-042'}, format='json')
        got = self.control('ELE-01')
        self.assertEqual(got['completeness']['status'], 'DOCUMENTED')  # une valeur mesurée de 0 est une donnée, pas un vide
        self.assertEqual(Decimal(got['measurements'][0]['measured_value']), Decimal('0'))

    def test_zones_unique_and_per_dossier(self):
        r = self.client.post('/api/v1/inspection/zones/', {'mission_site': str(self.ms.pk), 'name': 'Atelier 1'}, format='json')
        self.assertEqual(r.status_code, 201)
        dup = self.client.post('/api/v1/inspection/zones/', {'mission_site': str(self.ms.pk), 'name': 'atelier 1'}, format='json')
        self.assertEqual(dup.status_code, 409)
        c = self.control('INC-01')
        self.as_user(self.e2)
        zone_other = self.client.post('/api/v1/inspection/zones/', {'mission_site': str(self.other.pk), 'name': 'Zone B'}, format='json').data
        self.as_user(self.e1)
        self.assertEqual(self.patch(c, zone=zone_other['id']).data['code'], 'zone_other_site')

    def test_extra_control_for_a_zone(self):
        zone = self.client.post('/api/v1/inspection/zones/', {'mission_site': str(self.ms.pk), 'name': 'Chaufferie'}, format='json').data
        q = self.control('INC-01')['question']
        r = self.client.post('/api/v1/inspection/controls/', {'mission_site': str(self.ms.pk), 'question': q, 'zone': zone['id']}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['zone_name'], 'Chaufferie')
        again = self.client.post('/api/v1/inspection/controls/', {'mission_site': str(self.ms.pk), 'question': q, 'zone': zone['id']}, format='json')
        self.assertEqual(again.status_code, 409)
        self.assertEqual(len(self.controls()), 4)


class SummaryTests(FieldBase):
    def test_numerator_denominator_by_theme(self):
        self.as_user(self.e1)
        c1, c2, c3 = (self.control(x) for x in ('INC-01', 'INC-02', 'ELE-01'))
        self.patch(c1, rating='SATISFACTORY', verification_mode='DIRECT_OBSERVATION', finding='OK')
        self.upload([c1['id']])
        self.patch(c2, rating='NOT_APPLICABLE', na_reason='Sans objet')
        s = self.client.get('/api/v1/inspection/controls/summary/', {'mission_site': str(self.ms.pk)}).data
        self.assertEqual((s['overall']['total'], s['overall']['applicable'], s['overall']['documented'], s['overall']['na_justified'], s['overall']['pending']), (3, 2, 1, 1, 1))
        inc = next(t for t in s['themes'] if t['label'] == 'Incendie')
        self.assertEqual((inc['applicable'], inc['documented']), (1, 1))
        self.assertEqual(inc['rate'], 100.0)
        chk = self.client.get('/api/v1/inspection/controls/submission-check/', {'mission_site': str(self.ms.pk)}).data
        self.assertFalse(chk['ready'])  # ELE-01 reste non vérifié
        self.assertEqual(chk['pending'], 1)
