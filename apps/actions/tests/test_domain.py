from datetime import date

from django.test import SimpleTestCase

from apps.actions.domain import rules as r

D = date(2027, 1, 20)


class TargetAndPriorityTests(SimpleTestCase):
    def test_default_scale_p1_same_day_then_30_90_180_days(self):
        self.assertEqual(r.target_due(D, r.DEFAULT_TARGET_DAYS['P1']), D)
        self.assertEqual(r.target_due(D, 30), date(2027, 2, 19))
        self.assertEqual(r.target_due(D, 90), date(2027, 4, 20))
        self.assertEqual(r.target_due(D, 180), date(2027, 7, 19))

    def test_most_urgent_wins(self):
        self.assertEqual(r.most_urgent(['P3', 'P1', 'P4']), 'P1')
        self.assertEqual(r.most_urgent(['', 'P4']), 'P4')
        self.assertIsNone(r.most_urgent(['', None]))


class OverdueTests(SimpleTestCase):
    T = date(2027, 2, 1)

    def test_agreed_due_governs_over_target(self):
        agreed = date(2027, 3, 1)
        self.assertEqual(r.overdue('OPEN', agreed, self.T, date(2027, 2, 15)), (False, 0, 'AGREED'))  # cible dépassée mais échéance convenue non
        self.assertEqual(r.overdue('OPEN', agreed, self.T, date(2027, 3, 11)), (True, 10, 'AGREED'))

    def test_without_agreed_due_target_is_used_and_basis_is_flagged(self):
        self.assertEqual(r.overdue('IN_PROGRESS', None, self.T, date(2027, 2, 11)), (True, 10, 'TARGET'))

    def test_due_day_itself_is_not_late(self):
        self.assertFalse(r.overdue('OPEN', None, self.T, self.T)[0])
        self.assertTrue(r.overdue('OPEN', None, self.T, date(2027, 2, 2))[0])

    def test_only_active_actions_can_be_late(self):
        for st in ('CLOSED_VERIFIED', 'CANCELLED'):
            self.assertFalse(r.overdue(st, None, self.T, date(2028, 1, 1))[0])
        self.assertTrue(r.overdue('BLOCKED', None, self.T, date(2027, 6, 1))[0])


class RequirementsTests(SimpleTestCase):
    def test_p1_requires_measure_recipient_and_time(self):
        self.assertEqual(r.p1_missing('P1', '', '', None), ['p1_measure', 'p1_recipient', 'p1_notified_at'])
        self.assertEqual(r.p1_missing('P1', 'Consignation du poste', 'M. Diallo', '2027-01-20T10:00'), [])
        self.assertEqual(r.p1_missing('P2', '', '', None), [])

    def test_verified_closure_requires_proof_date_and_verifier(self):
        self.assertEqual(r.closure_missing(None, None, None), ['evidence', 'closed_on', 'verified_by'])
        self.assertEqual(r.closure_missing(object(), D, object()), [])

    def test_budget_of_a_shared_intervention_counts_once(self):
        # une action rattachée à 3 constats apparaît 3 fois dans une jointure : son budget ne vaut pourtant qu'une fois
        self.assertEqual(r.budget_total([('a', 1_000_000), ('a', 1_000_000), ('a', 1_000_000), ('b', 500_000)]), 1_500_000)
        self.assertEqual(r.budget_total([('a', 0), ('b', None)]), 0)

    def test_tracking_transitions(self):
        self.assertTrue(r.tracking_allowed('OPEN', 'IN_PROGRESS'))
        self.assertFalse(r.tracking_allowed('OPEN', 'OPEN'))
        self.assertFalse(r.tracking_allowed('CLOSED_VERIFIED', 'OPEN'))
