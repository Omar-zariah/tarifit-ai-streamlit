import sqlite3
import tempfile
import unittest
from pathlib import Path

from upgrade import upgrade


class UpgradeTests(unittest.TestCase):
    def test_preserves_existing_data_and_creates_backup(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            target = root / 'old_tarifit_ai'
            target.mkdir()
            (target / 'app.py').write_text('old app', encoding='utf-8')
            (target / 'learning.py').write_text('old learning', encoding='utf-8')
            (target / 'Modelfile').write_text('FROM qwen2.5-coder:3b', encoding='utf-8')
            (target / 'data').mkdir()
            (target / 'data' / 'reviewed_examples.jsonl').write_text('{"old":true}', encoding='utf-8')
            db = target / 'data' / 'corrections.sqlite3'
            with sqlite3.connect(db) as con:
                con.execute('CREATE TABLE demo (x TEXT)')
                con.execute('INSERT INTO demo VALUES ("hello")')
                con.commit()
            backup = upgrade(target)
            self.assertEqual((target / 'Modelfile').read_text(), 'FROM qwen2.5-coder:3b')
            self.assertEqual((target / 'data' / 'reviewed_examples.jsonl').read_text(), '{"old":true}')
            self.assertEqual((backup / 'app.py').read_text(), 'old app')
            with sqlite3.connect(backup / 'data' / 'corrections.sqlite3') as con:
                self.assertEqual(con.execute('SELECT x FROM demo').fetchone()[0], 'hello')
            with sqlite3.connect(db) as con:
                self.assertEqual(con.execute('SELECT x FROM demo').fetchone()[0], 'hello')
            self.assertTrue((target / 'imports.py').is_file())


if __name__ == '__main__':
    unittest.main()
