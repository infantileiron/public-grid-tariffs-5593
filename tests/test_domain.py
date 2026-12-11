from unittest import TestCase

from app.domain.contracts import POLICY,Q,RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply


C={'actor':'demo-viewer','role':'viewer','generation':1,'revision':1}
WITHDRAW={'rate':'RATE-W1','revision':4,'day':'2026-12-09','notice':'停投函 19-N'}


def merge(records,operation):
    index={row['id']:row for row in records}
    index.update((row['id'],row) for row in operation['changes'])
    return list(index.values())


class TariffTests(TestCase):
    def test_as_of_tariff_rounds_all_energy_with_fixed_charge(self):
        answer=evaluate(Q,RECORDS,POLICY,C)
        self.assertEqual(answer['items'][0]['preview_cents'],13180)
        self.assertTrue(answer['items'][0]['watching'])

    def test_stop_selling_defeats_saved_preference_on_effective_date(self):
        rows=merge(RECORDS,apply('withdraw_rate',WITHDRAW,RECORDS,POLICY,C))
        self.assertEqual(evaluate(Q,rows,POLICY,C)['items'][0]['id'],'RATE-W2')
        self.assertEqual(evaluate(dict(Q,day='2026-12-08'),rows,POLICY,C)['items'][0]['id'],'RATE-W1')

    def test_across_year_season_includes_february_and_excludes_april(self):
        self.assertEqual(evaluate(dict(Q,day='2027-02-01'),RECORDS,POLICY,C)['items'][0]['id'],'RATE-W1')
        self.assertEqual(evaluate(dict(Q,day='2027-04-01'),RECORDS,POLICY,C)['items'],[])

    def test_preferences_cannot_bypass_meter_or_usage_restrictions(self):
        self.assertEqual(evaluate(dict(Q,meter='basic'),RECORDS,POLICY,C)['items'][0]['id'],'RATE-W2')
        self.assertEqual(evaluate(dict(Q,usage='shop'),RECORDS,POLICY,C)['items'],[])

    def test_aliases_only_match_relevant_season(self):
        self.assertEqual(evaluate(dict(Q,text='ｗｉｎｔｅｒ'),RECORDS,POLICY,C)['season'],'winter')
        self.assertEqual(evaluate(dict(Q,text='热期'),RECORDS,POLICY,C)['items'],[])

    def test_follow_revalidates_current_tariff_and_version(self):
        payload={'watch':'SUB-02','rate':'RATE-W2','revision':2,'eligibility':Q}
        subscription=apply('follow_rate',payload,RECORDS,POLICY,C)
        self.assertEqual(subscription['response']['rate'],'RATE-W2')
        with self.assertRaisesRegex(ValueError,'条件不适用'):
            apply('follow_rate',dict(payload,revision=1),RECORDS,POLICY,C)

    def test_stop_date_and_notice_must_be_valid_and_current(self):
        for bad in (dict(WITHDRAW,revision=3),dict(WITHDRAW,day='2028-01-01'),dict(WITHDRAW,notice='白桦公告 12-B')):
            with self.assertRaises(ValueError):
                apply('withdraw_rate',bad,RECORDS,POLICY,C)

    def test_bad_calendar_dates_and_partial_loads_rejected(self):
        for bad in (dict(Q,day='2026-02-31'),dict(Q,kwh=[3,4]),dict(Q,kwh=[True,3,5])):
            with self.assertRaises(ValueError):
                evaluate(bad,RECORDS,POLICY,C)
