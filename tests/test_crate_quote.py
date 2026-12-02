import json
from pathlib import Path
from unittest import TestCase

from cratefit.schema import CrateRequest, PackingOption, LoadReview
from cratefit.crate_quote import service
from cratefit.crate_quote import publication as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'vibration_crates.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['crate_quote']
BASE_FACTS = ('pickup_depot', 'sculpture_cm', 'handling_mode')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **packing_details):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | packing_details}
    return LoadReview(CrateRequest.parse(request))


class TestBusinessRules(TestCase):
    def test_reject_duplicate_references(self):
        # TRAP-14: same sheet has two competing updates for a single business key.
        updates = [ROWS[0], ROWS[0]]
        stored, denied = service.apply_patch([], updates, 1)
        self.assertEqual(stored, [])
        self.assertEqual([row['code'] for row in denied], ['duplicate_patch_key'] * 2)

    def test_all_supplied_rows_round_trip(self):
        stored, denied = service.apply_patch([], ROWS, 1)
        self.assertEqual(denied, [])
        self.assertEqual(len(stored), len(ROWS))
        actual = [type(row['ref']) for row in stored]
        self.assertEqual(actual, [str] * len(ROWS))

    def test_tombstone_writes_one_record(self):
        stored, _ = service.apply_patch([], ROWS, 1)
        after, denied = service.apply_patch(stored, [{'ref': ROWS[0]['ref'], 'delete': True}], 2)
        self.assertEqual(denied, [])
        self.assertEqual(len(after), len(stored) - 1)
        self.assertNotIn(ROWS[0]['ref'], {row['ref'] for row in after})


    def test_empty_decision(self):
        # TRAP-43: a result with no entries has an explicit empty business action.
        result = incoming()
        service.evaluate(result, ROWS)
        self.assertEqual(result.crate_quotes, [])
        self.assertTrue(result.loading_trace['decision'].endswith('_no_action'))

    def test_output_rejects_below_minimum(self):
        result = incoming()
        result.rentable_bins['weak'] = PackingOption('weak', 'evidence', 'one', {}).vote('match', -1.)
        service.evaluate(result, ROWS)
        self.assertEqual(result.load_rejections['below_evidence_floor'], 1)
        self.assertEqual(result.crate_quotes, [])

    def test_publication_respects_group_cap(self):
        result = incoming()
        result.rentable_bins = {ref: PackingOption(ref, 'available', 'north', {}).vote('match', float(score))
                          for score, ref in enumerate(('key-a', 'key-b', 'key-c'), 1)}
        service.evaluate(result, [dict(ROWS[0], group_cap=1)])
        self.assertEqual([row['ref'] for row in result.crate_quotes], ['key-c'])
        self.assertEqual(result.load_rejections['publication_group_limit'], 2)


def priced(ref, fee, stock, score=1.0, group='north'):
    details = {'depot_fee': fee, 'available_crates': stock,
               'packing': {'orientation': (36, 42, 58), 'clearance_cm': (6.0, 7.0, 8.0)}}
    return PackingOption(ref, ref, group, details).vote('match', score)


class TestBatchAllocation(TestCase):
    POLICY = dict(ROWS[0], group_cap=20)

    def evaluate(self, frame, options, policy=None):
        frame.rentable_bins.update({option.ref: option for option in options})
        service.evaluate(frame, [policy or self.POLICY])
        return frame

    def test_mixed_plan_splits_batch_and_marks_take(self):
        # 两款便宜箱混用更省钱：推荐单照领各款件数，单款用量不超过可租库存。
        frame = incoming(required_crates=5.0)
        self.evaluate(frame, [priced('crate-a', 30.0, 3.0), priced('crate-b', 31.0, 5.0),
                              priced('crate-c', 99.0, 9.0)])
        takes = {row['ref']: row['take'] for row in frame.crate_quotes}
        self.assertEqual(takes, {'crate-a': 3, 'crate-b': 2, 'crate-c': 0})
        self.assertLessEqual(takes['crate-a'], 3)
        plan = frame.loading_trace['batch_plan']
        self.assertEqual(plan['status'], 'ready')
        self.assertEqual(plan['rent'], 152.0)
        self.assertEqual(plan['types'], 2)
        self.assertEqual(plan['take'], {'crate-a': 3, 'crate-b': 2})
        self.assertIn('crate_quote_receipt', frame.loading_trace)

    def test_changeover_fee_prefers_single_type(self):
        # 换工装成本计入总账：混装省下的租金抵不过工装耽误时改回单款直供。
        options = [priced('crate-a', 30.0, 3.0), priced('crate-b', 31.0, 5.0)]
        mixed = self.evaluate(incoming(required_crates=5.0), options,
                              policy=dict(self.POLICY, changeover_fee=2.0))
        self.assertEqual({row['ref']: row['take'] for row in mixed.crate_quotes},
                         {'crate-a': 3, 'crate-b': 2})
        solo = self.evaluate(incoming(required_crates=5.0), options,
                             policy=dict(self.POLICY, changeover_fee=5.0))
        self.assertEqual({row['ref']: row['take'] for row in solo.crate_quotes},
                         {'crate-a': 0, 'crate-b': 5})
        self.assertEqual(solo.loading_trace['batch_plan']['rent'], 155.0)
        self.assertEqual(solo.loading_trace['batch_plan']['types'], 1)

    def test_over_budget_refuses_issuance_exact_to_cent(self):
        # 整单租金以分核算：超预算一分钱也拒签，回执留空。
        frame = incoming(required_crates=3.0, rental_ceiling=90.2)
        self.evaluate(frame, [priced('crate-a', 30.07, 3.0)])
        self.assertEqual(frame.crate_quotes, [])
        self.assertEqual(frame.load_rejections['rental_budget_exceeded'], 1)
        plan = frame.loading_trace['batch_plan']
        self.assertEqual(plan['status'], 'over_budget')
        self.assertEqual(plan['rent'], 90.21)
        self.assertNotIn('crate_quote_receipt', frame.loading_trace)
        exact = incoming(required_crates=3.0, rental_ceiling=90.21)
        self.evaluate(exact, [priced('crate-a', 30.07, 3.0)])
        self.assertEqual([row['take'] for row in exact.crate_quotes], [3])

    def test_rounding_never_passes_an_extra_penny(self):
        # 0.1+0.1+0.1 的浮点误差不得影响整单租金判定。
        frame = incoming(required_crates=3.0, rental_ceiling=0.3)
        self.evaluate(frame, [priced('crate-a', 0.1, 3.0)])
        self.assertEqual([row['take'] for row in frame.crate_quotes], [3])
        over = incoming(required_crates=3.0, rental_ceiling=0.29)
        self.evaluate(over, [priced('crate-a', 0.1, 3.0)])
        self.assertEqual(over.crate_quotes, [])
        self.assertEqual(over.load_rejections['rental_budget_exceeded'], 1)

    def test_shortage_stops_issuance_and_reports_gap(self):
        # 合格库存凑不齐整批：停签、回执留空并报缺几件。
        frame = incoming(required_crates=10.0)
        self.evaluate(frame, [priced('crate-a', 30.0, 3.0), priced('crate-b', 31.0, 4.0)])
        self.assertEqual(frame.crate_quotes, [])
        self.assertEqual(frame.load_rejections['crate_supply_shortage'], 1)
        plan = frame.loading_trace['batch_plan']
        self.assertEqual(plan['status'], 'shortage')
        self.assertEqual(plan['qualified_stock'], 7)
        self.assertEqual(plan['shortage'], 3)
        self.assertNotIn('crate_quote_receipt', frame.loading_trace)

    def test_unpriced_or_empty_stock_types_cannot_cover(self):
        frame = incoming(required_crates=2.0)
        self.evaluate(frame, [PackingOption('unpriced', 'unpriced', 'north',
                                            {'available_crates': 5.0}).vote('match', 1.0),
                              priced('empty', 10.0, 0.0)])
        self.assertEqual(frame.crate_quotes, [])
        self.assertEqual(frame.loading_trace['batch_plan']['shortage'], 2)

    def test_no_batch_request_keeps_list_untouched(self):
        frame = incoming()
        self.evaluate(frame, [priced('crate-a', 30.0, 3.0)])
        self.assertEqual(len(frame.crate_quotes), 1)
        self.assertNotIn('take', frame.crate_quotes[0])
        self.assertNotIn('batch_plan', frame.loading_trace)

    def test_changeover_fee_round_trips_through_publication(self):
        stored, denied = service.apply_patch([], [dict(ROWS[0], changeover_fee=2.5)], 1)
        self.assertEqual(denied, [])
        self.assertEqual(stored[0]['changeover_fee'], 2.5)
        stored, denied = service.apply_patch([], [dict(ROWS[0], changeover_fee=2.555)], 1)
        self.assertEqual(stored, [])
        self.assertEqual(denied[0]['code'], 'invalid_precision')
