import json
import tempfile
import unittest
from pathlib import Path
from prepare import prepare, normalize_space, load_reviewed


class PrepareTests(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(normalize_space("  a   b\n c "), "a b c")

    def test_filters_unreviewed_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "examples.jsonl"
            items = [
                {"instruction": "q", "response": "a", "reviewed": True, "consent": True},
                {"instruction": "q", "response": "a", "reviewed": True, "consent": True},
                {"instruction": "q2", "response": "a2", "reviewed": False, "consent": True},
                {"instruction": "q3", "response": "a3", "reviewed": True, "consent": False},
            ]
            source.write_text("\n".join(json.dumps(x) for x in items), encoding="utf-8")
            result = prepare(source, Path(tmp) / "data")
            self.assertEqual(result, {"train": 1, "valid": 0, "skipped": 3})
            records, skipped = load_reviewed(source)
            self.assertEqual(len(records), 1)
            self.assertEqual(skipped, 3)
            self.assertEqual(records[0]["messages"][-1]["content"], "a")


if __name__ == "__main__":
    unittest.main()
