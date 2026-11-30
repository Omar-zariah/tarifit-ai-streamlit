"""Local correction store, speaker review, and cautious Tarifit example retrieval.

Nothing in pending/rejected status can influence chat replies or training exports.
Only original, consented, approved data is used. SQLite lives on the user's PC.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / 'data'
DB_PATH = DATA_DIR / 'corrections.sqlite3'
LEGACY_FILE = DATA_DIR / 'reviewed_examples.jsonl'
DIALECTS = (
    'All Rif dialects',
    'Nador / Ayt Nsar',
    'Al Hoceima',
    'Driouch',
    'Berkane',
    'Ayt Waryagher',
    'Ayt Tuzin',
    'Ayt Said',
    'Ayt Bouyahyi',
    'Ayt Temsamane',
    'Ayt Iznasen',
    'Other Rif variety',
    'Unspecified',
)
GENERAL_DIALECTS = {'All Rif dialects', 'Unspecified', 'unspecified'}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def normalize(text: str) -> str:
    text = unicodedata.normalize('NFC', str(text)).casefold()
    return ' '.join(re.findall(r'\w+', text, flags=re.UNICODE))


def init_db(path: Path = DB_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.execute('PRAGMA busy_timeout = 10000')
        db.execute('''
            CREATE TABLE IF NOT EXISTS corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                reviewed_at TEXT,
                instruction TEXT NOT NULL,
                original_answer TEXT NOT NULL DEFAULT '',
                response TEXT NOT NULL,
                dialect TEXT NOT NULL,
                contributor TEXT NOT NULL DEFAULT '',
                source_notes TEXT NOT NULL DEFAULT '',
                consent INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK(status IN ('pending', 'approved', 'rejected')),
                reviewer TEXT NOT NULL DEFAULT '',
                review_notes TEXT NOT NULL DEFAULT ''
            )
        ''')
        db.execute('CREATE INDEX IF NOT EXISTS idx_corrections_status ON corrections(status)')
        db.commit()


def submit_correction(
    instruction: str,
    response: str,
    dialect: str,
    *,
    original_answer: str = '',
    contributor: str = '',
    source_notes: str = '',
    consent: bool = False,
    path: Path = DB_PATH,
) -> int:
    instruction, response = instruction.strip(), response.strip()
    if not instruction or not response:
        raise ValueError('Question and corrected answer are required.')
    if len(instruction) > 3000 or len(response) > 3000 or len(original_answer) > 3000:
        raise ValueError('Question and responses must be 3000 characters or fewer.')
    if dialect not in DIALECTS:
        raise ValueError('Choose a valid dialect.')
    if original_answer.strip() and response == original_answer.strip():
        raise ValueError('Please enter a corrected answer that differs from the AI response.')
    if not consent:
        raise ValueError('Permission to store and use this example is required.')
    init_db(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        cursor = db.execute('''
            INSERT INTO corrections
                (created_at, instruction, original_answer, response, dialect,
                 contributor, source_notes, consent, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'pending')
        ''', (utc_now(), instruction, original_answer.strip(), response, dialect,
              contributor.strip()[:120], source_notes.strip()[:400]))
        db.commit()
        return int(cursor.lastrowid)


def list_corrections(status: str = 'pending', limit: int = 100, path: Path = DB_PATH) -> list[dict]:
    if status not in {'pending', 'approved', 'rejected'}:
        raise ValueError('Unknown review status.')
    init_db(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(
            'SELECT * FROM corrections WHERE status=? ORDER BY id DESC LIMIT ?',
            (status, max(1, min(limit, 1000))))]


def review_correction(
    correction_id: int,
    action: str,
    *,
    reviewer: str,
    verified: bool = False,
    rights_checked: bool = False,
    edited_response: str | None = None,
    edited_dialect: str | None = None,
    review_notes: str = '',
    path: Path = DB_PATH,
) -> None:
    if action not in ('approved', 'rejected'):
        raise ValueError('Review action must be approved or rejected.')
    if action == 'approved' and not (verified and rights_checked and reviewer.strip()):
        raise ValueError('Approval requires a reviewer, native-speaker verification, and permission check.')
    if edited_dialect is not None and edited_dialect not in DIALECTS:
        raise ValueError('Choose a valid dialect.')
    if edited_response is not None and (not edited_response.strip() or len(edited_response) > 3000):
        raise ValueError('Approved response cannot be empty or over 3000 characters.')
    init_db(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        current = db.execute('SELECT status, consent FROM corrections WHERE id=?', (correction_id,)).fetchone()
        if current is None:
            raise ValueError('Correction not found.')
        if current[0] != 'pending':
            raise ValueError('This example is no longer pending review.')
        if action == 'approved' and current[1] != 1:
            raise ValueError('Contributor permission is missing.')
        fields = ['status=?', 'reviewed_at=?', 'reviewer=?', 'review_notes=?']
        values: list = [action, utc_now(), reviewer.strip()[:120], review_notes.strip()[:1000]]
        if edited_response is not None:
            fields.append('response=?')
            values.append(edited_response.strip())
        if edited_dialect is not None:
            fields.append('dialect=?')
            values.append(edited_dialect)
        values.append(correction_id)
        db.execute(f'UPDATE corrections SET {", ".join(fields)} WHERE id=?', values)
        db.commit()


def approved_from_db(path: Path = DB_PATH) -> list[dict]:
    if not path.exists():
        return []
    init_db(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute('''
            SELECT instruction, response, dialect, reviewer, source_notes
            FROM corrections WHERE status='approved' AND consent=1 ORDER BY id
        ''').fetchall()
    return [{
        'instruction': row['instruction'], 'response': row['response'],
        'dialect': row['dialect'], 'reviewed': True, 'consent': True,
        'reviewer': row['reviewer'], 'source': 'approved_local_correction',
        'source_notes': row['source_notes'],
    } for row in rows]


def approved_from_legacy(path: Path = LEGACY_FILE) -> list[dict]:
    if not path.exists():
        return []
    records = []
    for idx, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f'Malformed old dataset at line {idx}: {exc}') from exc
        if (isinstance(row, dict) and row.get('reviewed') is True and
                row.get('consent') is True and row.get('instruction') and row.get('response')):
            records.append(row)
    return records


def all_approved(legacy_path: Path = LEGACY_FILE, db_path: Path = DB_PATH) -> list[dict]:
    """Merge approved legacy examples and approved v2 corrections; preserve variants."""
    results: dict[tuple[str, str, str], dict] = {}
    for row in approved_from_legacy(legacy_path) + approved_from_db(db_path):
        key = (normalize(row['instruction']), normalize(row['response']), row.get('dialect', '').casefold())
        results[key] = row
    return list(results.values())


def exact_match(prompt: str, dialect: str, examples: list[dict]) -> tuple[str | None, bool]:
    """Return approved answer or dialect-labeled alternatives; never guess cross-dialect.

    Returns (answer, is_approved_match).
    """
    candidates = [r for r in examples if normalize(r['instruction']) == normalize(prompt)]
    if not candidates:
        return None, False
    if dialect not in GENERAL_DIALECTS:
        local = [r for r in candidates if r.get('dialect') == dialect]
        if local:
            candidates = local
        else:
            candidates = [r for r in candidates if r.get('dialect') in GENERAL_DIALECTS]
            if not candidates:
                return None, False
    unique_answers = {}
    for r in candidates:
        unique_answers.setdefault(normalize(r['response']), []).append(r)
    if len(unique_answers) == 1:
        return candidates[-1]['response'], True
    alternatives = [f"- {r.get('dialect', 'Unspecified')}: {r['response']}" for r in candidates]
    return ('Reviewed examples give different regional answers. Choose a dialect or review these variants:\n' +
            '\n'.join(dict.fromkeys(alternatives))), True


def relevant_examples(prompt: str, dialect: str, examples: list[dict], limit: int = 4) -> list[dict]:
    words = set(normalize(prompt).split())
    if not words:
        return []
    ranked = []
    for index, row in enumerate(examples):
        row_dialect = row.get('dialect', 'Unspecified')
        if dialect not in GENERAL_DIALECTS and row_dialect not in GENERAL_DIALECTS and row_dialect != dialect:
            continue  # Avoid teaching a region-specific form as a different region's dialect.
        known = set(normalize(row['instruction']).split())
        overlap = len(words & known)
        if not overlap:
            continue
        score = 2 * overlap / max(1, len(words)) + overlap / max(1, len(known))
        if dialect not in GENERAL_DIALECTS and row_dialect == dialect:
            score += 1
        ranked.append((score, index, row))
    ranked.sort(key=lambda t: (-t[0], -t[1]))
    return [row for _, _, row in ranked[:limit]]


def export_jsonl(examples: list[dict]) -> str:
    permitted = [r for r in examples if r.get('reviewed') is True and r.get('consent') is True]
    return ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in permitted)
