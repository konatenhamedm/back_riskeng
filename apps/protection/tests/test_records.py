from apps.inspections.tests.helpers import FieldBase
from apps.reporting.tests.helpers import ReportBase, docx_text, pdf_text

P = '/api/v1/protection'


class RecordsTests(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)

    def post(self, resource, **body):
        r = self.client.post(f'{P}/{resource}/', {'mission_site': str(self.ms.pk), **body}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        return r.data

    def test_check_result_is_derived_from_values_and_never_conform_by_default(self):
        ok = self.post('checks', kind='EXTINGUISHERS', criterion='Pression RIA', required_value='4', measured_value='5', unit='bar')
        self.assertEqual((ok['result'], ok['derived']), ('CONFORM', True))
        bad = self.post('checks', kind='WATER', criterion='Débit', required_value='60', measured_value='40', unit='m3/h')
        self.assertEqual(bad['result'], 'NON_CONFORM')
        lte = self.post('checks', kind='ELECTRICAL', criterion='Résistance de terre', compare='LTE', required_value='10', measured_value='12')
        self.assertEqual(lte['result'], 'NON_CONFORM')
        empty = self.post('checks', kind='DETECTION', criterion='Centrale en bon état')
        self.assertEqual((empty['result'], empty['derived']), ('NOT_ASSESSED', False))
        manual = self.post('checks', kind='DETECTION', criterion='Centrale en bon état', result='CONFORM')
        self.assertEqual(manual['result'], 'CONFORM')
        up = self.client.patch(f"{P}/checks/{empty['id']}/", {'required_value': '1', 'measured_value': '0', 'result': 'CONFORM'}, format='json')
        self.assertEqual(up.data['result'], 'NON_CONFORM')                       # une valeur mesurée l'emporte sur une saisie manuelle

    def test_claims_belong_to_the_site_across_missions_and_start_to_confirm(self):
        c = self.post('claims', occurred_on='2024-03-02', cause='Court-circuit', amount_fcfa='12500000', consequences='Arrêt 5 jours')
        self.assertEqual((c['to_confirm'], c['source']), (True, 'DECLARED'))
        listed = self.client.get(f'{P}/claims/', {'mission_site': str(self.ms.pk)}).data
        self.assertEqual([x['cause'] for x in listed], ['Court-circuit'])
        self.assertEqual(self.client.get(f'{P}/claims/', {'mission_site': str(self.other.pk)}).status_code, 403)   # dossier d'un autre ingénieur
        self.assertEqual(self.client.patch(f"{P}/claims/{c['id']}/", {'to_confirm': False}, format='json').data['to_confirm'], False)

    def test_interview_defaults_to_uncorroborated(self):
        i = self.post('interviews', interviewee='M. Diallo', function='Directeur', statement='Les extincteurs sont contrôlés chaque année.')
        self.assertEqual(i['corroboration'], 'UNCORROBORATED')
        up = self.client.patch(f"{P}/interviews/{i['id']}/", {'corroboration': 'CONTRADICTED'}, format='json')
        self.assertEqual(up.data['corroboration_label'], 'Contredit')

    def test_scope_and_rights(self):
        o = self.post('checks', kind='OTHER', criterion='x')
        self.as_user(self.e2)                                                      # ingénieur non affecté à ce dossier
        self.assertEqual(self.client.get(f'{P}/checks/', {'mission_site': str(self.ms.pk)}).status_code, 403)
        self.assertEqual(self.client.patch(f"{P}/checks/{o['id']}/", {'criterion': 'y'}, format='json').status_code, 403)
        self.assertEqual(self.client.post(f'{P}/claims/', {'mission_site': str(self.ms.pk), 'cause': 'x'}, format='json').status_code, 403)

    def test_evidence_must_belong_to_the_same_dossier(self):
        from apps.evidence.infrastructure.models import Evidence
        self.assertFalse(Evidence.objects.exists())
        r = self.client.post(f'{P}/interviews/', {'mission_site': str(self.ms.pk), 'interviewee': 'A', 'statement': 'b', 'evidence': '00000000-0000-0000-0000-000000000000'}, format='json')
        self.assertEqual(r.status_code, 400)


class RecordsInReportTests(ReportBase):
    def test_records_appear_in_word_and_pdf_snapshot(self):
        self.fill(self.ms)
        for k, body in (('checks', {'kind': 'WATER', 'criterion': 'Débit poteau 2', 'required_value': '60', 'measured_value': '40', 'unit': 'm3/h'}),
                        ('claims', {'occurred_on': '2024-03-02', 'cause': 'Court-circuit tableau', 'amount_fcfa': '12500000'}),
                        ('interviews', {'interviewee': 'M. Diallo', 'function': 'Directeur', 'statement': 'Maintenance annuelle effectuée.'})):
            r = self.client.post(f'{P}/{k}/', {'mission_site': str(self.ms.pk), **body}, format='json')
            self.assertEqual(r.status_code, 201, r.data)
        self.validate(self.ms)
        rep = self.new_report(self.ms, self.rev)
        pub = self.publish(rep['id'])
        self.assertEqual(pub.status_code, 200, pub.data)
        d, p = docx_text(self.download(rep['id'], 'docx')), pdf_text(self.download(rep['id'], 'pdf'))
        for must in ('Relevés de protection', 'Débit poteau 2', 'Non conforme', 'Court-circuit tableau', 'À confirmer', 'Entretiens', 'Maintenance annuelle effectuée.', 'Non corroboré'):
            self.assertIn(must, d, f'Word : {must}')
        for must in ('Relevés de protection', 'Court-circuit tableau', 'Maintenance annuelle effectuée.'):
            self.assertIn(must, p, f'PDF : {must}')
