import uuid

from apps.actions.infrastructure.models import Action
from apps.inspections.infrastructure.models import Measurement, Zone
from apps.inspections.tests.helpers import FieldBase


class ClientIdCreationTests(FieldBase):
    """Saisie hors connexion : zones, mesures et actions sont créées avec un id choisi par le client, et rejouables."""

    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def test_zone_created_with_client_id_is_replayable(self):
        zid = str(uuid.uuid4())
        body = {'id': zid, 'mission_site': str(self.ms.pk), 'name': 'Chaufferie'}
        a = self.client.post('/api/v1/inspection/zones/', body, format='json')
        self.assertEqual((a.status_code, a.data['id']), (201, zid))
        b = self.client.post('/api/v1/inspection/zones/', body, format='json')          # rejeu (réseau coupé avant la réponse)
        self.assertEqual((b.status_code, b.data['id']), (200, zid))
        self.assertEqual(Zone.objects.filter(mission_site=self.ms, name='Chaufferie').count(), 1)

    def test_client_id_taken_elsewhere_is_refused(self):
        zid = str(uuid.uuid4())
        self.client.post('/api/v1/inspection/zones/', {'id': zid, 'mission_site': str(self.ms.pk), 'name': 'A'}, format='json')
        self.as_user(self.e2)
        r = self.client.post('/api/v1/inspection/zones/', {'id': zid, 'mission_site': str(self.other.pk), 'name': 'B'}, format='json')
        self.assertEqual((r.status_code, r.data['code']), (409, 'client_id_taken'))

    def test_invalid_client_id(self):
        r = self.client.post('/api/v1/inspection/zones/', {'id': 'pas-un-uuid', 'mission_site': str(self.ms.pk), 'name': 'X'}, format='json')
        self.assertEqual((r.status_code, r.data['code']), (400, 'invalid_client_id'))

    def test_measurement_with_client_id_then_patched_by_that_id(self):
        c = self.controls(self.ms)[0]
        mid = str(uuid.uuid4())
        a = self.client.post(f"/api/v1/inspection/controls/{c['id']}/measurements/", {'id': mid, 'label': 'Pression'}, format='json')
        self.assertEqual((a.status_code, a.data['id']), (201, mid))
        again = self.client.post(f"/api/v1/inspection/controls/{c['id']}/measurements/", {'id': mid, 'label': 'Pression'}, format='json')
        self.assertEqual(again.status_code, 200)
        up = self.client.patch(f'/api/v1/inspection/measurements/{mid}/', {'measured_value': '5.2', 'unit': 'bar'}, format='json')
        self.assertEqual(up.status_code, 200, up.data)
        self.assertEqual(Measurement.objects.filter(control_id=c['id']).count(), 1)

    def test_action_with_client_id_is_replayable_and_gets_its_code_on_sync(self):
        c = self.controls(self.ms)[1]
        self.patch(c, rating='INSUFFICIENT', priority='P2', verification_mode='DIRECT_OBSERVATION', finding='x')
        aid = str(uuid.uuid4())
        body = {'id': aid, 'mission_site': str(self.ms.pk), 'expected_result': 'Remplacer', 'controls': [c['id']], 'responsible': 'Maintenance'}
        a = self.client.post('/api/v1/actions/', body, format='json')
        self.assertEqual((a.status_code, a.data['id']), (201, aid), a.data)
        self.assertTrue(a.data['code'].startswith('ACT-'))
        b = self.client.post('/api/v1/actions/', body, format='json')
        self.assertEqual((b.status_code, b.data['id']), (200, aid))
        self.assertEqual(Action.objects.filter(mission_site=self.ms).count(), 1)
