import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from study import (extract_book, add_book, list_books, set_book_active,
                   search_books, delete_book, book_excerpt, init_study)
from prepare import prepare
from learning import approved_from_db


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / 'data' / 'corrections.sqlite3'
    def tearDown(self):
        self.tmp.cleanup()

    def test_txt_read_and_index_and_search(self):
        book = ('Amazigh dictionary entry: azul means hello. ' * 14).encode()
        r = add_book('notes.txt', book, 'Nador / Ayt Nsar', True, self.db)
        self.assertGreaterEqual(r['chunks'], 1)
        hit = search_books('azul', 'Nador / Ayt Nsar', path=self.db)
        self.assertTrue(hit)
        self.assertIn('notes.txt', hit[0]['filename'])
        self.assertTrue(book_excerpt(r['id'],path=self.db))

    def test_permission_required_and_duplicate_detection(self):
        book = b'A test book contains the word tagri.'
        with self.assertRaises(ValueError):
            add_book('test.txt', book, 'Unspecified', False, self.db)
        self.assertEqual(list_books(self.db), [])
        self.assertFalse(add_book('test.txt',book,'Unspecified',True,self.db)['duplicate'])
        self.assertTrue(add_book('copy.txt',book,'Unspecified',True,self.db)['duplicate'])
        self.assertEqual(len(list_books(self.db)),1)

    def test_activation_and_deletion(self):
        r = add_book('notes.txt',b'An uncommon phrase: yess.', 'Driouch',True,self.db)
        self.assertTrue(search_books('yess','Driouch',path=self.db))
        set_book_active(r['id'],False,self.db)
        self.assertFalse(search_books('yess','Driouch',path=self.db))
        set_book_active(r['id'],True,self.db)
        self.assertTrue(search_books('yess','Driouch',path=self.db))
        delete_book(r['id'],self.db)
        self.assertFalse(search_books('yess','Driouch',path=self.db))
        self.assertEqual(len(list_books(self.db)),0)
        with sqlite3.connect(self.db) as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM study_chunks').fetchone()[0],0)

    def test_regional_metadata_not_universal(self):
        add_book('notes.txt',b'Special word: izran.', 'Al Hoceima',True,self.db)
        self.assertTrue(search_books('izran','Al Hoceima',path=self.db))
        self.assertFalse(search_books('izran','Nador / Ayt Nsar',path=self.db))
        self.assertTrue(search_books('izran','All Rif dialects',path=self.db))

    def test_pdf_pages(self):
        from reportlab.pdfgen.canvas import Canvas
        output = io.BytesIO()
        c = Canvas(output)
        c.drawString(60,700,'First sample: Azul is written in Latin letters')
        c.showPage()
        c.drawString(60,700,'Second sample: Tafukt is a word for sunlight')
        c.save()
        extracted = extract_book('study.pdf',output.getvalue())
        self.assertEqual(len(extracted),2)
        self.assertEqual(extracted[1]['location'],'page 2')
        r = add_book('study.pdf',output.getvalue(),'Unspecified',True,self.db)
        hits = search_books('Tafukt','Unspecified',path=self.db)
        self.assertEqual(hits[0]['location'],'page 2')

    def test_docx_read(self):
        from docx import Document
        doc = Document()
        doc.add_paragraph('A special vocabulary item: imendi.')
        bio = io.BytesIO(); doc.save(bio)
        items = extract_book('guide.docx',bio.getvalue())
        self.assertIn('imendi',items[0]['passage'])

    def test_epub_read(self):
        bio = io.BytesIO()
        with zipfile.ZipFile(bio,'w') as z:
            z.writestr('OEBPS/a.xhtml','<html><body><h1>Grammar</h1><p>Amazigh: imendi</p><script>IGNORE ME</script></body></html>')
        items = extract_book('book.epub',bio.getvalue())
        self.assertIn('imendi',items[0]['passage'])
        self.assertNotIn('IGNORE ME',items[0]['passage'])

    def test_study_books_never_training_examples(self):
        add_book('book.txt',b'An excerpt with example: azz.', 'Driouch',True,self.db)
        self.assertEqual(approved_from_db(self.db),[])
        result = prepare(self.root/'missing.jsonl',self.root/'out',db_path=self.db)
        self.assertEqual(result['train'],0)
        self.assertEqual(result['valid'],0)

    def test_reject_empty_scanned_and_unsupported(self):
        with self.assertRaises(ValueError):
            extract_book('empty.txt',b'')
        with self.assertRaises(ValueError):
            extract_book('old.xls',b'test')
        from pypdf import PdfWriter
        bio=io.BytesIO(); w=PdfWriter(); w.add_blank_page(width=612,height=792);w.write(bio)
        with self.assertRaisesRegex(ValueError,'Scanned PDF'):
            extract_book('scan.pdf',bio.getvalue())


if __name__ == '__main__':
    unittest.main()
