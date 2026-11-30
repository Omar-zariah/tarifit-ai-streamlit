import io
import json
import tempfile
import unittest
from pathlib import Path

from imports import (ImportRow, approved_references, discard_import, get_import,
                     list_imports, parse_uploaded, relevant_references,
                     review_import_as_reference, stage_import, submit_import_as_pair)
from learning import approved_from_db, list_corrections, review_correction
from prepare import prepare


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.db = self.base / 'data' / 'corrections.sqlite3'

    def tearDown(self):
        self.tmp.cleanup()

    def stage(self, rows):
        return stage_import(rows, 'lesson.csv', 'Contributor', True, self.db)

    def test_csv_semicolon_and_dialect(self):
        data = 'English;Tarifit;region\nHello;Azul;Nador\nBye;A;Driouch\n'.encode()
        rows = parse_uploaded('sentences.csv', data, 'Unspecified')
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].dialect, 'Nador / Ayt Nsar')
        self.assertEqual(rows[1].instruction, 'Bye')

    def test_csv_incomplete_pair_staged_as_passage_not_invented(self):
        rows = parse_uploaded('source.csv', b'question,answer\nSomething,\n', 'Unspecified')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].kind, 'passage')
        self.assertFalse(rows[0].response)

    def test_xlsx_multiple_sheets(self):
        from openpyxl import Workbook
        w = Workbook()
        sheet = w.active
        sheet.append(['question', 'answer', 'dialect'])
        sheet.append(['Q1', 'A1', 'Driouch'])
        other = w.create_sheet('Second')
        other.append(['English', 'Tarifit'])
        other.append(['Hi', 'Azul'])
        mem = io.BytesIO()
        w.save(mem)
        rows = parse_uploaded('vocab.xlsx', mem.getvalue(), 'Unspecified')
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].dialect, 'Driouch')
        self.assertIn('Second', rows[1].source_ref)

    def test_txt_conversation_multiline(self):
        payload = 'User: Question one\nextra context\nAssistant: Response one\nUser: Question two\nAssistant: Response two'.encode()
        parsed = parse_uploaded('chats.txt', payload, 'Al Hoceima')
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0].instruction, 'Question one\nextra context')
        self.assertEqual(parsed[1].response, 'Response two')

    def test_reference_text_and_pdf_extraction(self):
        rows = parse_uploaded('book.txt', b'Paragraph one.\n\nParagraph two.', 'Unspecified')
        self.assertEqual([r.kind for r in rows], ['passage','passage'])
        from reportlab.pdfgen import canvas
        bio = io.BytesIO()
        c = canvas.Canvas(bio)
        c.drawString(80, 700, 'A Tarifit reference passage on page one')
        c.showPage()
        c.drawString(80, 700, 'Page two passage')
        c.save()
        rows_pdf = parse_uploaded('reference.pdf', bio.getvalue(), 'Driouch')
        self.assertGreaterEqual(len(rows_pdf), 2)
        self.assertTrue(any('page 2' in r.source_ref for r in rows_pdf))

    def test_json_chat(self):
        src = json.dumps([{'role':'user','content':'Q'}, {'role':'assistant','content':'A'}]).encode()
        rows = parse_uploaded('chat.json', src, 'Nador / Ayt Nsar')
        self.assertEqual((rows[0].instruction, rows[0].response), ('Q', 'A'))
        src2 = b'{"instruction":"Q2","response":"A2","dialect":"Driouch"}\n'
        self.assertEqual(parse_uploaded('pairs.jsonl', src2, 'Unspecified')[0].dialect, 'Driouch')

    def test_requires_rights_and_no_automatic_use(self):
        row = ImportRow(kind='pair', instruction='Q', response='A', dialect='Driouch')
        with self.assertRaises(ValueError):
            stage_import([row], 'x.csv', '', False, self.db)
        self.assertEqual(self.stage([row])['imported'], 1)
        self.assertEqual(self.stage([row])['imported'], 0)
        self.assertEqual(approved_from_db(self.db), [])
        self.assertEqual(prepare(self.base / 'missing.jsonl', self.base / 'out', db_path=self.db)['train'], 0)
        entry = list_imports('staged', path=self.db)[0]
        with self.assertRaises(ValueError):
            submit_import_as_pair(entry['id'], 'Q', 'A', 'Driouch', '', self.db)
        correction_id = submit_import_as_pair(entry['id'], 'Q', 'A', 'Driouch', 'Author', self.db)
        self.assertEqual(get_import(entry['id'], self.db)['status'], 'submitted')
        self.assertEqual(list_corrections('pending', path=self.db)[0]['id'], correction_id)
        self.assertEqual(approved_from_db(self.db), [])
        review_correction(correction_id, 'approved', reviewer='Speaker',
                          verified=True, rights_checked=True, path=self.db)
        self.assertEqual(approved_from_db(self.db)[0]['response'], 'A')
        result = prepare(self.base / 'missing.jsonl', self.base / 'out', db_path=self.db)
        self.assertEqual(result['train'], 1)

    def test_reference_requires_separate_approval(self):
        self.stage([ImportRow(kind='passage', passage='A specific Rif phrase is found here', dialect='Driouch')])
        item_id = list_imports('staged', path=self.db)[0]['id']
        self.assertEqual(approved_references(self.db), [])
        with self.assertRaises(ValueError):
            review_import_as_reference(item_id, 'Driouch', 'Reviewer', True, False,
                                       'A specific Rif phrase is found here', self.db)
        review_import_as_reference(item_id, 'Driouch', 'Reviewer', True, True,
                                   'A specific Rif phrase is found here', self.db)
        refs = approved_references(self.db)
        self.assertEqual(len(refs), 1)
        self.assertEqual(len(relevant_references('specific phrase', 'Driouch', refs)), 1)
        self.assertEqual(relevant_references('specific phrase', 'Nador / Ayt Nsar', refs), [])
        self.assertEqual(approved_from_db(self.db), [])

    def test_reject_discard(self):
        self.stage([ImportRow(kind='passage', passage='Any text', dialect='Unspecified')])
        item = list_imports('staged', path=self.db)[0]
        discard_import(item['id'], self.db)
        self.assertEqual(len(list_imports('discarded', path=self.db)), 1)
        with self.assertRaises(ValueError):
            discard_import(item['id'], self.db)

    def test_reject_oversize_and_unsupported(self):
        with self.assertRaises(ValueError):
            parse_uploaded('test.exe', b'something', 'Driouch')
        with self.assertRaises(ValueError):
            parse_uploaded('test.txt', b'1' * (12*1024*1024 + 1), 'Driouch')
        with self.assertRaises(ValueError):
            self.stage([ImportRow(kind='pair', instruction=f'Q{i}', response='A', dialect='Driouch')
                        for i in range(1501)])


if __name__ == '__main__':
    unittest.main()
