from datetime import date

from django.core import mail

from apps.accounts.models import AuditLog
from apps.actions.infrastructure.models import Action
from apps.inspections.tests.helpers import FieldBase
from apps.missions.infrastructure.models import PriorityScale, PriorityScaleLevel


class Base(FieldBase):
    def setUp(self):
        super().setUp()
        self.as_user(self.e1)
        self.c1, self.c2 = self.control('INC-01'), self.control('INC-02')

    def rate(self, c, rating, priority='', **extra):
        r = self.patch(c, rating=rating, priority=priority, verification_mode='DIRECT_OBSERVATION', finding='Constat', **extra)
        assert r.status_code == 200, r.data
        return r.data

    def create(self, controls=(), **body):
        payload = {'mission_site': str(self.ms.pk), 'expected_result': 'Remplacer les détecteurs', 'responsible': 'Chef de maintenance', **body}
        if controls:
            payload['controls'] = [c['id'] for c in controls]
        return self.client.post('/api/v1/actions/', payload, format='json')

    def act(self, pk, path='', method='post', **body):
        return getattr(self.client, method)(f'/api/v1/actions/{pk}/{path}', body, format='json')


class CreationAndAlertTests(Base):
    def test_r04_p1_triggers_alert_and_same_day_due(self):
        c = self.rate(self.c1, 'INSUFFICIENT', 'P1')
        r = self.create([c])
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data['priority'], 'P1')                         # reprise du constat
        self.assertEqual(r.data['target_due'], r.data['issued_on'])        # échéance le jour même
        self.assertEqual(r.data['code'], 'ACT-001')
        self.assertTrue(r.data['p1_alert'])
        self.assertEqual(r.data['p1_missing'], ['p1_measure', 'p1_recipient', 'p1_notified_at'])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('ALERTE P1', mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ['rev@r.test'])                 # le responsable de la mission est alerté dès la saisie
        self.as_user(self.rev)
        alerts = self.client.get('/api/v1/actions/alerts/').data
        self.assertEqual([a['code'] for a in alerts], ['ACT-001'])
        self.as_user(self.e1)
        self.act(r.data['id'], method='patch', p1_measure='Consignation du poste', p1_recipient='M. Diallo', p1_notified_at='2027-01-20T10:30:00Z')
        self.assertEqual(self.act(r.data['id'], method='get').data['p1_missing'], [])

    def test_codes_are_sequential_per_dossier(self):
        a = self.create([self.rate(self.c1, 'TO_IMPROVE', 'P3')])
        b = self.create([self.rate(self.c2, 'TO_IMPROVE', 'P3')])
        self.assertEqual((a.data['code'], b.data['code']), ('ACT-001', 'ACT-002'))

    def test_priority_required_without_prioritized_control(self):
        self.assertEqual(self.create().data['code'], 'priority_required')

    def test_target_follows_the_missions_scale(self):
        scale = PriorityScale.objects.create(name='Barème client')
        for p, d in (('P1', 0), ('P2', 10), ('P3', 45), ('P4', 365)):
            PriorityScaleLevel.objects.create(scale=scale, priority=p, label=p, color='#000', target_days=d)
        self.mission.priority_scale = scale
        self.mission.save()
        r = self.create(priority='P2', issued_on='2027-01-20')
        self.assertEqual(r.data['target_due'], '2027-01-30')  # 10 jours, pas 30
        r = self.act(r.data['id'], method='patch', priority='P4')
        self.assertEqual(r.data['target_due'], '2028-01-20')  # modifier la priorité recalcule l'échéance cible

    def test_cannot_link_controls_of_another_dossier(self):
        self.as_user(self.e2)
        foreign = self.control('INC-01', self.other)
        self.as_user(self.e1)
        self.assertEqual(self.create([foreign], priority='P2').data['code'], 'control_other_site')

    def test_action_makes_insufficient_control_documented_and_cancel_reopens_it(self):
        c = self.rate(self.c1, 'INSUFFICIENT', 'P2')
        self.upload([c['id']])
        self.assertEqual([m['code'] for m in self.control('INC-01')['completeness']['missing']], ['action'])
        a = self.create([c], priority='P2').data
        got = self.control('INC-01')
        self.assertEqual(got['completeness']['status'], 'DOCUMENTED')
        self.assertEqual([x['code'] for x in got['actions']], ['ACT-001'])
        self.as_user(self.rev)
        self.act(a['id'], 'cancel/', reason='Doublon avec ACT-002')
        self.as_user(self.e1)
        self.assertEqual([m['code'] for m in self.control('INC-01')['completeness']['missing']], ['action'])


class SharedInterventionTests(Base):
    def test_one_action_for_several_constats_proposes_most_urgent_and_traces_reviewer_decision(self):
        c1, c2 = self.rate(self.c1, 'INSUFFICIENT', 'P1'), self.rate(self.c2, 'TO_IMPROVE', 'P3')
        r = self.create([c1, c2], budget_fcfa='1500000')
        self.assertEqual((r.data['priority'], r.data['proposed_priority']), ('P1', 'P1'))   # la plus urgente est proposée
        self.assertTrue(r.data['priority_conflict'])                                           # P1 et P3 liés : le relecteur doit trancher
        low = self.create([c1, c2], priority='P3', expected_result='Autre')
        self.assertTrue(low.data['priority_conflict'])
        self.assertEqual(self.act(low.data['id'], 'decide-priority/', priority='P2').status_code, 403)  # pas à l'ingénieur
        self.as_user(self.rev)
        d = self.act(low.data['id'], 'decide-priority/', priority='P2', reason='Mesure provisoire en place')
        self.assertEqual(d.status_code, 200, d.data)
        self.assertEqual((d.data['priority'], d.data['priority_conflict']), ('P2', False))
        self.assertEqual([(x['proposed_priority'], x['retained_priority'], x['decided_by_name']) for x in d.data['decisions']], [('P1', 'P2', 'rev T')])
        ok = self.act(r.data['id'], 'decide-priority/', priority='P1', reason='Confirmée : risque immédiat')   # confirmer la plus urgente est aussi une décision tracée
        self.assertEqual((ok.data['priority'], ok.data['priority_conflict']), ('P1', False))
        single = self.create([self.control('INC-01')], expected_result='Un seul constat')
        self.assertFalse(single.data['priority_conflict'])
        self.assertTrue(AuditLog.objects.filter(action='VALUE_EDIT', after__priority='P2').exists())

    def test_budget_is_counted_once_even_with_several_constats(self):
        c1, c2 = self.rate(self.c1, 'INSUFFICIENT', 'P2'), self.rate(self.c2, 'TO_IMPROVE', 'P2')
        self.create([c1, c2], budget_fcfa='1000000')                         # une intervention, deux constats
        self.create([c1], budget_fcfa='500000', expected_result='Formation')
        cancelled = self.create([c2], budget_fcfa='9999999', expected_result='Annulée').data
        zero = self.create([c2], budget_fcfa='0', expected_result='Gratuite').data
        unknown = self.create([c2], expected_result='Budget à chiffrer').data
        self.as_user(self.rev)
        self.act(cancelled['id'], 'cancel/', reason='Hors périmètre')
        s = self.client.get('/api/v1/actions/summary/', {'mission_site': str(self.ms.pk)}).data
        self.assertEqual(float(s['budget_fcfa']), 1_500_000.0)               # 1 M + 0,5 M + 0 ; l'annulée est exclue
        self.assertEqual(s['budget_missing'], 1)                              # seul « à chiffrer » (NULL) ; le 0 est une donnée
        self.assertEqual(s['total'], 5)
        self.assertEqual(zero['budget_fcfa'], '0.0000')
        self.assertIsNone(unknown['budget_fcfa'])


class OverdueTests(Base):
    def setUp(self):
        super().setUp()
        self.a = self.create(priority='P2', issued_on='2027-01-01').data   # cible : 31/01/2027

    def get(self, as_of):
        return self.act(self.a['id'], f'?as_of={as_of}', method='get').data

    def test_target_basis_when_no_agreed_due(self):
        d = self.get('2027-02-15')
        self.assertEqual((d['is_overdue'], d['days_late'], d['due_basis'], str(d['due_date'])), (True, 15, 'TARGET', '2027-01-31'))
        self.assertFalse(self.get('2027-01-31')['is_overdue'])

    def test_agreed_due_overrides_target_and_only_manager_sets_it(self):
        self.assertEqual(self.act(self.a['id'], method='patch', agreed_due='2027-03-01').status_code, 403)
        self.as_user(self.rev)
        self.assertEqual(self.act(self.a['id'], method='patch', agreed_due='2027-03-01').status_code, 200)
        self.assertFalse(self.get('2027-02-15')['is_overdue'])
        d = self.get('2027-03-10')
        self.assertEqual((d['is_overdue'], d['days_late'], d['due_basis']), (True, 9, 'AGREED'))

    def test_overdue_filter_and_summary_at_follow_up_date(self):
        self.create(priority='P4', issued_on='2027-01-01')
        self.assertEqual(self.client.get('/api/v1/actions/?overdue=true&as_of=2027-02-15').data['count'], 1)
        self.assertEqual(self.client.get('/api/v1/actions/?overdue=true&as_of=2027-01-15').data['count'], 0)
        s = self.client.get('/api/v1/actions/summary/?as_of=2027-02-15').data
        self.assertEqual((s['overdue'], s['overdue_on_target_basis']), (1, 1))
        self.assertEqual(s['active_by_priority'], {'P2': 1, 'P4': 1})

    def test_closed_or_cancelled_action_is_never_late(self):
        self.as_user(self.rev)
        self.act(self.a['id'], 'cancel/', reason='Sans objet')
        self.assertFalse(self.get('2030-01-01')['is_overdue'])

    def test_invalid_follow_up_date_rejected(self):
        self.assertEqual(self.client.get('/api/v1/actions/?as_of=demain').status_code, 400)


class FollowUpTests(Base):
    def setUp(self):
        super().setUp()
        self.a = self.create(priority='P2', issued_on='2027-01-10').data

    def test_postponement_keeps_author_reason_and_dates(self):
        self.assertEqual(self.act(self.a['id'], 'postpone/', new_due='2027-03-01', reason='x').status_code, 403)
        self.as_user(self.rev)
        self.assertEqual(self.act(self.a['id'], 'postpone/', new_due='2027-03-01', reason='  ').status_code, 400)
        r = self.act(self.a['id'], 'postpone/', new_due='2027-03-01', reason='Pièce en commande')
        self.act(self.a['id'], 'postpone/', new_due='2027-04-15', reason='Retard fournisseur')
        got = self.act(self.a['id'], method='get').data
        self.assertEqual(r.status_code, 200)
        self.assertEqual([(p['old_due'], p['new_due'], p['reason'], p['author_name']) for p in got['postponements']],
                         [('2027-02-09', '2027-03-01', 'Pièce en commande', 'rev T'), ('2027-03-01', '2027-04-15', 'Retard fournisseur', 'rev T')])
        self.assertEqual(got['agreed_due'], '2027-04-15')

    def test_verified_closure_needs_proof_date_and_verifier(self):
        self.as_user(self.rev)
        r = self.act(self.a['id'], 'close/')
        self.assertEqual((r.status_code, r.data['code']), (400, 'closure_incomplete'))
        self.assertIn('evidence', r.data['missing'])
        self.assertEqual(self.act(self.a['id'], method='get').data['status'], 'OPEN')
        self.as_user(self.e2)
        foreign = self.upload(ms=self.other).data
        self.as_user(self.rev)
        self.assertEqual(self.act(self.a['id'], 'close/', evidence=foreign['id']).data['code'], 'evidence_other_site')
        self.as_user(self.e1)
        proof = self.upload().data
        self.as_user(self.rev)
        ok = self.act(self.a['id'], 'close/', evidence=proof['id'], closed_on='2027-02-01')
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual((ok.data['status'], str(ok.data['closed_on']), ok.data['verified_by_name'], str(ok.data['closure_evidence'])), ('CLOSED_VERIFIED', '2027-02-01', 'rev T', proof['id']))
        self.assertEqual(self.act(self.a['id'], method='patch', expected_result='x').data['code'], 'action_closed')
        self.assertTrue(AuditLog.objects.filter(action='VALIDATE', object_id=self.a['id']).exists())

    def test_closure_after_the_visit_is_distinguished(self):
        self.client.post(f'/api/v1/mission-sites/{self.ms.pk}/visits/', {'visited_on': '2027-01-20'}, format='json')
        proof = self.upload().data
        self.as_user(self.rev)
        done = self.act(self.a['id'], 'close/', evidence=proof['id'], closed_on='2027-03-05').data
        self.assertTrue(done['closed_after_visit'])

    def test_cancellation_needs_a_reason(self):
        self.as_user(self.rev)
        self.assertEqual(self.act(self.a['id'], 'cancel/', reason='').status_code, 400)
        r = self.act(self.a['id'], 'cancel/', reason='Remplacée par ACT-005')
        self.assertEqual((r.data['status'], r.data['cancel_reason']), ('CANCELLED', 'Remplacée par ACT-005'))
        self.assertEqual(self.act(self.a['id'], 'cancel/', reason='encore').data['code'], 'action_closed')

    def test_tracking_transitions(self):
        self.assertEqual(self.act(self.a['id'], 'track/', status='IN_PROGRESS').data['status'], 'IN_PROGRESS')
        self.assertEqual(self.act(self.a['id'], 'track/', status='BLOCKED', ).data['status'], 'BLOCKED')
        self.assertEqual(self.act(self.a['id'], 'track/', status='BLOCKED').data['code'], 'invalid_transition')
        self.assertEqual(self.act(self.a['id'], 'track/', status='CLOSED_VERIFIED').status_code, 400)  # la clôture a sa propre route


class PermissionsTests(Base):
    def setUp(self):
        super().setUp()
        self.a = self.create(priority='P2').data

    def test_r02_other_engineer_cannot_see_or_touch_actions(self):
        self.as_user(self.e2)
        self.assertEqual(self.act(self.a['id'], method='get').status_code, 403)
        self.assertEqual(self.act(self.a['id'], method='patch', expected_result='x').status_code, 403)
        self.assertEqual(self.client.get('/api/v1/actions/').data['count'], 0)
        self.assertEqual(self.client.get('/api/v1/actions/alerts/').data, [])
        r = self.client.post('/api/v1/actions/', {'mission_site': str(self.ms.pk), 'expected_result': 'x', 'priority': 'P2'}, format='json')
        self.assertEqual(r.status_code, 403)

    def test_admin_reads_everything_but_does_not_verify_or_decide(self):
        self.as_user(self.admin)
        self.assertEqual(self.client.get('/api/v1/actions/').data['count'], 1)
        for path, body in (('cancel/', {'reason': 'x'}), ('postpone/', {'new_due': '2027-05-01', 'reason': 'x'}), ('decide-priority/', {'priority': 'P1'})):
            self.assertEqual(self.act(self.a['id'], path, **body).status_code, 403, path)
        self.assertEqual(self.act(self.a['id'], method='patch', expected_result='x').status_code, 403)

    def test_unrelated_reviewer_is_refused(self):
        from apps.accounts.models import User
        from apps.common.roles import Role
        other = User.objects.create_user('rev3@r.test', 'Mot-de-passe-solide-1', first_name='R', last_name='3', role=Role.REVIEWER)
        self.as_user(other)
        self.assertEqual(self.act(self.a['id'], method='get').status_code, 403)
        self.assertEqual(self.act(self.a['id'], 'cancel/', reason='x').status_code, 403)

    def test_engineer_cannot_set_manager_fields_on_create(self):
        r = self.create(priority='P2', agreed_due='2027-12-31', expected_result='Autre')
        self.assertIsNone(r.data['agreed_due'])  # ignoré : l'échéance convenue appartient au responsable

    def test_engineer_edit_locked_after_submission_manager_can_still_follow_up(self):
        self.client.post(f'/api/v1/mission-sites/{self.ms.pk}/transition/', {'target': 'SUBMITTED'}, format='json')
        self.assertEqual(self.act(self.a['id'], method='patch', expected_result='x').data['code'], 'site_locked')
        self.as_user(self.rev)
        self.assertEqual(self.act(self.a['id'], method='patch', obstacle='Budget non validé').status_code, 200)
        self.assertEqual(Action.objects.get(pk=self.a['id']).obstacle, 'Budget non validé')

    def test_filters(self):
        self.create(priority='P1', expected_result='Urgence')
        self.assertEqual(self.client.get('/api/v1/actions/?priority=P1').data['count'], 1)
        self.assertEqual(self.client.get('/api/v1/actions/?status=OPEN&priority=P1,P2').data['count'], 2)
        self.assertEqual(self.client.get('/api/v1/actions/?q=Urgence').data['count'], 1)
