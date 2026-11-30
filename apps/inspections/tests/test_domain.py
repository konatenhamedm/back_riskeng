from django.test import SimpleTestCase

from apps.inspections.domain import completeness as d

OK = dict(verification_mode='DIRECT_OBSERVATION', finding='RAS', evidence_count=1, assessed_on='2027-01-20', has_engineer=True, na_reason='',
          priority='', action_count=0, test_measurement_ok=False)


def ev(rating, **kw):
    return d.evaluate(rating=rating, **{**OK, **kw})


class CompletenessTests(SimpleTestCase):
    def test_initial_value_is_pending_even_if_empty(self):
        self.assertEqual(ev('NOT_VERIFIED', verification_mode='', finding='', evidence_count=0).status, d.PENDING)

    def test_not_applicable_requires_reason(self):
        self.assertEqual(ev('NOT_APPLICABLE'), d.Completeness(d.NA_ANOMALY, ('na_reason',)))
        self.assertEqual(ev('NOT_APPLICABLE', na_reason='  ').status, d.NA_ANOMALY)  # espaces seuls = pas de motif
        self.assertEqual(ev('NOT_APPLICABLE', na_reason='Pas de chaudière').status, d.NA_JUSTIFIED)

    def test_satisfactory_needs_five_elements_and_lists_each_missing_one(self):
        self.assertEqual(ev('SATISFACTORY').status, d.DOCUMENTED)
        c = ev('SATISFACTORY', verification_mode='', finding='', evidence_count=0, assessed_on=None, has_engineer=False)
        self.assertEqual(c.missing, ('verification_mode', 'finding', 'evidence', 'assessed_on', 'engineer'))
        self.assertEqual(c.status, d.INCOMPLETE)

    def test_to_improve_and_insufficient_also_need_priority_and_action(self):
        for r in ('TO_IMPROVE', 'INSUFFICIENT'):
            self.assertEqual(ev(r).missing, ('priority', 'action'))
            self.assertEqual(ev(r, priority='P2', action_count=1).status, d.DOCUMENTED)
        self.assertEqual(ev('INSUFFICIENT', priority='P1').missing, ('action',))  # R04 : « Insuffisant » sans action reste à traiter

    def test_documented_test_needs_measurement_with_unit_and_instrument(self):
        self.assertEqual(ev('SATISFACTORY', verification_mode='DOCUMENTED_TEST').missing, ('measurement',))
        self.assertEqual(ev('SATISFACTORY', verification_mode='DOCUMENTED_TEST', test_measurement_ok=True).status, d.DOCUMENTED)

    def test_summary_numerator_denominator(self):
        s = d.summarize([d.DOCUMENTED, d.DOCUMENTED, d.INCOMPLETE, d.PENDING, d.NA_JUSTIFIED, d.NA_ANOMALY])
        self.assertEqual((s['total'], s['applicable'], s['documented'], s['pending'], s['na_justified'], s['na_anomaly']), (6, 5, 2, 1, 1, 1))
        self.assertEqual(s['rate'], 40.0)
        self.assertIsNone(d.summarize([d.NA_JUSTIFIED])['rate'])
