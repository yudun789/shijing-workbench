import unittest

from production_local_cuts import merge_candidates, supplemental_candidates


class RoughCutCoverageTests(unittest.TestCase):
    def test_long_gap_and_restart_are_separate_review_candidates(self):
        first = '下面介绍汽车试验的分类'
        second = first + '以及各类的用途'
        words = [{'text': token, 'start': i, 'end': i + .6}
                 for i, token in enumerate(first)]
        words += [{'text': token, 'start': 17 + i * .2, 'end': 17.1 + i * .2}
                  for i, token in enumerate(second)]
        rows = {row['category']: row for row in supplemental_candidates(words)}
        self.assertEqual(set(rows), {'long_gap', 'possible_retake'})
        self.assertAlmostEqual(rows['long_gap']['end'], 16.7)
        self.assertAlmostEqual(rows['possible_retake']['start'], 0)
        self.assertLess(rows['possible_retake']['end'], 17)
        self.assertTrue(all(not row['enabled'] for row in rows.values()))

    def test_adopted_intervals_are_not_offered_again(self):
        selected = {'start': 4, 'end': 5, 'enabled': False}
        candidate = {'id': 'same', 'start': 4, 'end': 5}
        other = {'id': 'other', 'start': 9, 'end': 11}
        self.assertEqual(merge_candidates([candidate, other], [], [selected]), [other])
        self.assertFalse(selected['enabled'])
