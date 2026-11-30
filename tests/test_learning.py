import json
import tempfile
import unittest
from pathlib import Path

from learning import (
    all_approved, approved_from_db, exact_match, export_jsonl, list_corrections,
    relevant_examples, review_correction, submit_correction,
)
from prepare import prepare


class CorrectionWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db = root / 'data' / 'corrections.sqlite3'
        self.legacy = root / 'data' / 'reviewed_examples.jsonl'
        self.output = root / 'outputs'

    def tearDown(self):
        self.temp.cleanup()

    def submit(self, phrase='Question A', reply='Reply A', dialect='Nador / Ayt Nsar'):
        return submit_correction(phrase, reply, dialect, original_answer='bad', consent=True, path=self.db)

    def approve(self, number):
        review_correction(number, 'approved', reviewer='Reviewer', verified=True,
                          rights_checked=True, path=self.db)

    def test_pending_is_never_used_or_exported(self):
        record = self.submit()
        self.assertEqual(list_corrections('pending', path=self.db)[0]['id'], record)
        self.assertEqual(approved_from_db(self.db), [])
        self.assertEqual(export_jsonl(all_approved(self.legacy, self.db)), '')
        result = prepare(self.legacy, self.output, db_path=self.db)
        self.assertEqual(result['train'], 0)

    def test_approve_requires_review_and_consent(self):
        record = self.submit()
        with self.assertRaises(ValueError):
            review_correction(record, 'approved', reviewer='A', verified=False,
                              rights_checked=True, path=self.db)
        with self.assertRaises(ValueError):
            review_correction(record, 'approved', reviewer='', verified=True,
                              rights_checked=True, path=self.db)
        with self.assertRaises(ValueError):
            review_correction(record, 'approved', reviewer='A', verified=True,
                              rights_checked=False, path=self.db)
        self.approve(record)
        self.assertEqual(len(approved_from_db(self.db)), 1)
        with self.assertRaises(ValueError):
            self.approve(record)

    def test_rejected_remains_excluded(self):
        record = self.submit()
        review_correction(record, 'rejected', reviewer='', path=self.db)
        self.assertEqual(approved_from_db(self.db), [])
        self.assertEqual(list_corrections('rejected', path=self.db)[0]['id'], record)

    def test_edited_answer_and_dialect_apply_after_approval(self):
        record = self.submit()
        review_correction(record, 'approved', reviewer='Reader', verified=True,
                          rights_checked=True, edited_response='Correct new response',
                          edited_dialect='Driouch', path=self.db)
        row = approved_from_db(self.db)[0]
        self.assertEqual(row['response'], 'Correct new response')
        self.assertEqual(row['dialect'], 'Driouch')
        self.assertEqual(exact_match(' question a!? ', 'Driouch', [row]), ('Correct new response', True))
        self.assertEqual(exact_match('Question A', 'Al Hoceima', [row]), (None, False))

    def test_general_dialect_shows_verified_variants(self):
        first = self.submit('Question A', 'Answer N', 'Nador / Ayt Nsar')
        second = self.submit('Question A', 'Answer H', 'Al Hoceima')
        self.approve(first)
        self.approve(second)
        examples = approved_from_db(self.db)
        general, is_match = exact_match('Question A', 'All Rif dialects', examples)
        self.assertTrue(is_match)
        self.assertIn('Answer N', general)
        self.assertIn('Answer H', general)
        self.assertEqual(exact_match('Question A', 'Nador / Ayt Nsar', examples), ('Answer N', True))
        self.assertEqual(len(relevant_examples('Question A', 'Driouch', examples)), 0)

    def test_import_legacy_and_prepare_approved_only(self):
        self.legacy.parent.mkdir(parents=True, exist_ok=True)
        with self.legacy.open('w', encoding='utf-8') as f:
            f.write(json.dumps({'instruction': 'Old Q', 'response': 'Old A',
                                'reviewed': True, 'consent': True, 'dialect': 'Nador'}) + '\n')
        active = self.submit('New Q', 'New A')
        self.submit('Pending Q', 'Pending A')
        self.approve(active)
        self.assertEqual(len(all_approved(self.legacy, self.db)), 2)
        result = prepare(self.legacy, self.output, db_path=self.db)
        self.assertEqual(result['train'], 2)
        data = [json.loads(x) for x in (self.output / 'train.jsonl').read_text().splitlines()]
        self.assertEqual({x['messages'][-1]['content'] for x in data}, {'Old A', 'New A'})

    def test_empty_or_unconsented_corrections_rejected(self):
        with self.assertRaises(ValueError):
            submit_correction('', 'answer', 'Driouch', consent=True, path=self.db)
        with self.assertRaises(ValueError):
            submit_correction('Q', 'answer', 'Driouch', consent=False, path=self.db)
        with self.assertRaises(ValueError):
            submit_correction('Q', 'A', 'Unknown dialect', consent=True, path=self.db)


if __name__ == '__main__':
    unittest.main()
