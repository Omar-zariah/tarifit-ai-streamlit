"""Tarifit AI v3 document/conversation import and human-reviewed reference library.

Input files never execute and never become approved automatically. This module does
not store uploaded file bytes; it stages extracted text in SQLite. Avoid sending
sensitive/third-party content without permission.
"""
from __future__ import annotations

import csv
import hashlib
import io
import itertools
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from learning import DB_PATH, DIALECTS, GENERAL_DIALECTS, init_db, normalize, submit_correction, utc_now

MAX_BYTES = 12 * 1024 * 1024
MAX_ITEMS = 1500
MAX_TEXT = 3000  # v2 corrections limit
MAX_REFERENCE = 1500
STAGED = {'staged', 'submitted', 'approved_reference', 'discarded'}


@dataclass(frozen=True)
class ImportRow:
    kind: str  # pair or passage
    instruction: str = ''
    response: str = ''
    passage: str = ''
    dialect: str = 'Unspecified'
    source_ref: str = ''
    notes: str = ''


def clean(value: object) -> str:
    if value is None:
        return ''
    return unicodedata.normalize('NFC', str(value)).strip()


def decode_bytes(payload: bytes) -> str:
    for codec in ('utf-8-sig', 'utf-16'):
        try:
            return payload.decode(codec)
        except UnicodeError:
            pass
    raise ValueError('Cannot read text encoding. Save this file as UTF-8 or UTF-16.')


def canonical_header(header: object) -> str:
    name = clean(header).casefold().replace('-', '_').replace(' ', '_')
    # Common translations of column headers, not the content inside cells.
    aliases = {
        'instruction': {'instruction', 'question', 'prompt', 'user', 'input', 'source_text', 'source', 'english', 'francais', 'french', 'arabe', 'arabic', 'vraag', 'question_english'},
        'response': {'response', 'answer', 'assistant', 'output', 'target', 'target_text', 'tarifit', 'riffian', 'translation', 'traduction', 'reponse', 'antwoord'},
        'dialect': {'dialect', 'region', 'variety', 'dialecte', 'dialect_label'},
        'notes': {'notes', 'note', 'context', 'source_notes', 'comment'},
        'role': {'role', 'speaker', 'locuteur'},
        'content': {'content', 'message', 'text', 'texte', 'utterance'},
        'conversation_id': {'conversation_id', 'chat_id', 'thread_id', 'session_id'},
    }
    for normalized, options in aliases.items():
        if name in options:
            return normalized
    return name


def clean_dialect(raw: object, fallback: str) -> str:
    value = clean(raw)
    if value in DIALECTS:
        return value
    aliases = {x.casefold(): x for x in DIALECTS}
    aliases.update({'nador': 'Nador / Ayt Nsar', 'hoceima': 'Al Hoceima', 'al_hoceima': 'Al Hoceima',
                    'rif': 'All Rif dialects', 'general': 'All Rif dialects', '': fallback})
    return aliases.get(value.casefold(), fallback)


def split_passages(text: str, source: str, dialect: str) -> list[ImportRow]:
    """Keep intact paragraphs when possible; long paragraphs split into bounded snippets."""
    normalized = text.replace('\r\n', '\n').replace('\r', '\n').replace('\x00', '')
    paras = re.split(r'\n\s*\n', normalized)
    out: list[ImportRow] = []
    for n, paragraph in enumerate(paras, start=1):
        para = re.sub(r'\s+', ' ', paragraph).strip()
        if not para:
            continue
        while para:
            if len(para) <= MAX_REFERENCE:
                piece, para = para, ''
            else:
                cut = para.rfind(' ', 600, MAX_REFERENCE)
                if cut < 600:
                    cut = MAX_REFERENCE
                piece, para = para[:cut].strip(), para[cut:].strip()
            if piece:
                out.append(ImportRow(kind='passage', passage=piece, dialect=dialect,
                                     source_ref=f'{source} paragraph {n}'))
    return out


ROLE_RE = re.compile(r'^\s*(user|human|question|q|speaker\s*a|a|assistant|bot|ai|answer|speaker\s*b|b)\s*:\s*(.*)$', re.I)
USER_ROLES = {'user', 'human', 'question', 'q', 'speaker a', 'a'}
BOT_ROLES = {'assistant', 'bot', 'ai', 'answer', 'speaker b', 'b'}


def from_turns(turns: list[dict], source_ref: str, dialect: str) -> list[ImportRow]:
    """Produce adjacent user/assistant pairs without guessing missing dialogue turns."""
    out = []
    for n in range(1, len(turns)):
        a, b = turns[n-1], turns[n]
        if not isinstance(a, dict) or not isinstance(b, dict):
            continue
        left = clean(a.get('role', '')).casefold()
        right = clean(b.get('role', '')).casefold()
        if left in USER_ROLES and right in BOT_ROLES:
            prompt, answer = clean(a.get('content', '')), clean(b.get('content', ''))
            if prompt and answer and len(prompt) <= MAX_TEXT and len(answer) <= MAX_TEXT:
                out.append(ImportRow(kind='pair', instruction=prompt,
                                     response=answer, dialect=dialect, source_ref=f'{source_ref} turn {n}'))
    return out


def parse_conversation(text: str, source_ref: str, dialect: str) -> list[ImportRow]:
    turns: list[dict] = []
    for line in text.replace('\r', '').split('\n'):
        m = ROLE_RE.match(line)
        if m:
            key = re.sub(r'\s+', ' ', m.group(1)).lower()
            role = 'user' if key in USER_ROLES else 'assistant'
            turns.append({'role': role, 'content': m.group(2)})
        elif turns and line.strip():
            turns[-1]['content'] += '\n' + line.strip()
    return from_turns(turns, source_ref, dialect)


def parse_tabular(data_rows: list[list[object]], filename: str, fallback: str,
                  locator: str = 'row') -> list[ImportRow]:
    if not data_rows:
        return []
    names = [canonical_header(x) for x in data_rows[0]]
    if 'role' in names and 'content' in names:
        roleidx, contentidx = names.index('role'), names.index('content')
        convoidx = names.index('conversation_id') if 'conversation_id' in names else None
        diaidx = names.index('dialect') if 'dialect' in names else None
        output: list[ImportRow] = []
        group: list[dict] = []
        current_key = None
        current_dialect = fallback
        for row_number, line in enumerate(data_rows[1:], start=2):
            def cell(i): return clean(line[i]) if i is not None and i < len(line) else ''
            key = cell(convoidx) if convoidx is not None else 'single'
            if current_key is not None and key != current_key:
                output.extend(from_turns(group, f'{filename} {locator} conversation {current_key}', current_dialect))
                group = []
            current_key = key
            current_dialect = clean_dialect(cell(diaidx), fallback)
            role = cell(roleidx).lower()
            normalized_role = ('user' if role in USER_ROLES else 'assistant' if role in BOT_ROLES else '')
            if normalized_role and cell(contentidx):
                group.append({'role': normalized_role, 'content': cell(contentidx)})
        output.extend(from_turns(group, f'{filename} {locator} conversation {current_key}', current_dialect))
        return output
    if 'instruction' not in names or 'response' not in names:
        # Unstructured/spreadsheet vocabulary with unknown fields is not guessed.
        raise ValueError('Spreadsheet requires question/answer columns (e.g. English, Tarifit), or role/content for conversations.')
    qi, ai = names.index('instruction'), names.index('response')
    di = names.index('dialect') if 'dialect' in names else None
    ni = names.index('notes') if 'notes' in names else None
    result = []
    for n, row in enumerate(data_rows[1:], start=2):
        def cell(i): return clean(row[i]) if i is not None and i < len(row) else ''
        q, a = cell(qi), cell(ai)
        if q and a:
            if len(q) > MAX_TEXT or len(a) > MAX_TEXT:
                continue
            result.append(ImportRow(kind='pair', instruction=q, response=a,
                                    dialect=clean_dialect(cell(di), fallback),
                                    source_ref=f'{filename} {locator} {n}', notes=cell(ni)[:500]))
        elif q or a:
            # An incomplete pair is not silently discarded or made into an invented reply.
            result.extend(split_passages(q or a, f'{filename} {locator} {n}', fallback))
    return result


def parse_uploaded(filename: str, payload: bytes, dialect: str) -> list[ImportRow]:
    if dialect not in DIALECTS:
        raise ValueError('Unknown dialect.')
    if not payload:
        raise ValueError('File is empty.')
    if len(payload) > MAX_BYTES:
        raise ValueError('File larger than 12 MB. Split it into smaller files.')
    suffix = Path(filename).suffix.casefold()
    if suffix == '.csv':
        raw = decode_bytes(payload)
        try:
            reader = csv.reader(io.StringIO(raw), dialect=csv.Sniffer().sniff(raw[:8192], delimiters=',;\t'))
        except csv.Error:
            reader = csv.reader(io.StringIO(raw))
        rows = list(itertools.islice(reader, MAX_ITEMS + 2))
        return parse_tabular(rows, filename, dialect)
    if suffix == '.xlsx':
        from openpyxl import load_workbook
        try:
            wb = load_workbook(io.BytesIO(payload), read_only=True, data_only=True)
        except Exception as exc:
            raise ValueError(f'Cannot open Excel file: {exc}') from exc
        items: list[ImportRow] = []
        try:
            if len(wb.worksheets) > 12:
                raise ValueError('Excel workbook has more than 12 sheets. Split it into smaller workbooks.')
            for sheet in wb.worksheets:
                rows = list(itertools.islice(sheet.iter_rows(values_only=True), MAX_ITEMS + 2))
                if not any(any(v is not None for v in row) for row in rows):
                    continue
                items.extend(parse_tabular([list(r) for r in rows], f'{filename} / {sheet.title}', dialect))
        finally:
            wb.close()
        return items[:MAX_ITEMS + 1]
    if suffix == '.pdf':
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(payload), strict=False)
            if reader.is_encrypted:
                raise ValueError('Password-protected PDFs are unsupported. Supply an unlocked copy you can use.')
            if len(reader.pages) > 250:
                raise ValueError('PDF has more than 250 pages; split into smaller documents.')
            items = []
            for pageno, page in enumerate(reader.pages, start=1):
                page_text = page.extract_text() or ''
                items.extend(split_passages(page_text, f'{filename} page {pageno}', dialect))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f'Cannot extract PDF text: {exc}') from exc
        if not items:
            raise ValueError('No selectable text found in the PDF. Scanned-image PDFs need OCR before import.')
        return items[:MAX_ITEMS + 1]
    if suffix in ('.txt', '.md'):
        raw = decode_bytes(payload)
        dialogue = parse_conversation(raw, filename, dialect)
        return dialogue[:MAX_ITEMS + 1] if dialogue else split_passages(raw, filename, dialect)[:MAX_ITEMS + 1]
    if suffix in ('.json', '.jsonl'):
        raw = decode_bytes(payload)
        try:
            objects = [json.loads(line) for line in raw.splitlines() if line.strip()] if suffix == '.jsonl' else json.loads(raw)
        except (ValueError, TypeError) as exc:
            raise ValueError(f'Invalid JSON: {exc}') from exc
        if isinstance(objects, dict):
            objects = objects.get('conversations', objects.get('messages', objects.get('examples', [objects])))
        if not isinstance(objects, list):
            raise ValueError('JSON should contain a list of examples or chat messages.')
        if objects and isinstance(objects[0], dict) and {'role', 'content'} <= objects[0].keys():
            return from_turns(objects, filename, dialect)[:MAX_ITEMS + 1]
        out = []
        for ix, obj in enumerate(objects, start=1):
            if not isinstance(obj, dict):
                continue
            if 'messages' in obj and isinstance(obj['messages'], list):
                out.extend(from_turns(obj['messages'], f'{filename} conversation {ix}', clean_dialect(obj.get('dialect'), dialect)))
            else:
                q = clean(obj.get('instruction', obj.get('question', obj.get('input', ''))))
                a = clean(obj.get('response', obj.get('answer', obj.get('output', ''))))
                if q and a and len(q) <= MAX_TEXT and len(a) <= MAX_TEXT:
                    out.append(ImportRow('pair', q, a, '', clean_dialect(obj.get('dialect'), dialect),
                                         f'{filename} object {ix}', clean(obj.get('notes', ''))[:500]))
        return out[:MAX_ITEMS + 1]
    raise ValueError('Supported files: .xlsx, .csv, .pdf, .txt, .md, .json, .jsonl')


def db_connection(path: Path = DB_PATH):
    init_db(path)
    return sqlite3.connect(path, timeout=10)


def init_imports(path: Path = DB_PATH) -> None:
    with closing(db_connection(path)) as con:
        con.execute('''CREATE TABLE IF NOT EXISTS import_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
            source_name TEXT NOT NULL, source_ref TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL CHECK(kind IN ('pair','passage')),
            instruction TEXT NOT NULL DEFAULT '', response TEXT NOT NULL DEFAULT '',
            passage TEXT NOT NULL DEFAULT '', dialect TEXT NOT NULL,
            contributor TEXT NOT NULL DEFAULT '', source_notes TEXT NOT NULL DEFAULT '',
            rights_attested INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'staged'
                CHECK(status IN ('staged','submitted','approved_reference','discarded')),
            reviewer TEXT NOT NULL DEFAULT '', reviewed_at TEXT,
            correction_id INTEGER,
            fingerprint TEXT NOT NULL UNIQUE
        )''')
        con.execute('CREATE INDEX IF NOT EXISTS idx_import_status ON import_items(status)')
        con.commit()


def fingerprint(row: ImportRow) -> str:
    # Ignore filename so the same content cannot be inserted repeatedly from different files.
    content = '|'.join((row.kind, normalize(row.instruction), normalize(row.response),
                        normalize(row.passage), row.dialect))
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def stage_import(rows: list[ImportRow], filename: str, contributor: str,
                 rights_attested: bool, path: Path = DB_PATH) -> dict[str, int]:
    if not rights_attested:
        raise ValueError('Confirm that you own the content or have permission to use it.')
    if not rows:
        raise ValueError('No usable entries found. Check the file format.')
    if len(rows) > MAX_ITEMS:
        raise ValueError(f'Too many extracted entries ({len(rows)}). Limit is {MAX_ITEMS} per upload. Split the file.')
    init_imports(path)
    inserted, skipped = 0, 0
    with closing(db_connection(path)) as con:
        for row in rows:
            if row.kind not in ('pair', 'passage') or row.dialect not in DIALECTS:
                skipped += 1
                continue
            if row.kind == 'pair' and (not row.instruction or not row.response):
                skipped += 1
                continue
            if row.kind == 'passage' and not row.passage:
                skipped += 1
                continue
            if max(len(row.instruction), len(row.response), len(row.passage)) > MAX_TEXT:
                skipped += 1
                continue
            exists = con.execute('SELECT 1 FROM import_items WHERE fingerprint=?', (fingerprint(row),)).fetchone()
            if exists:
                skipped += 1
                continue
            con.execute('''INSERT INTO import_items
                (created_at,source_name,source_ref,kind,instruction,response,passage,dialect,
                 contributor,source_notes,rights_attested,fingerprint)
                VALUES (?,?,?,?,?,?,?,?,?,?,1,?)''',
                (utc_now(), filename[:240], row.source_ref[:400], row.kind,
                 row.instruction, row.response, row.passage, row.dialect,
                 contributor[:120], row.notes[:500], fingerprint(row)))
            inserted += 1
        con.commit()
    return {'imported': inserted, 'duplicates_or_skipped': skipped}


def list_imports(status: str = 'staged', limit: int = 200, path: Path = DB_PATH) -> list[dict]:
    if status not in STAGED:
        raise ValueError('Unknown import status.')
    init_imports(path)
    with closing(db_connection(path)) as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(
            'SELECT * FROM import_items WHERE status=? ORDER BY id DESC LIMIT ?',
            (status, min(max(1, limit), 1500)))]


def get_import(item_id: int, path: Path = DB_PATH) -> dict:
    init_imports(path)
    with closing(db_connection(path)) as con:
        con.row_factory = sqlite3.Row
        row = con.execute('SELECT * FROM import_items WHERE id=?', (item_id,)).fetchone()
        if row is None:
            raise ValueError('Import entry not found.')
        return dict(row)


def submit_import_as_pair(item_id: int, question: str, answer: str,
                          dialect: str, reviewer: str, path: Path = DB_PATH) -> int:
    """Transfer extracted material to existing pending corrections; does not approve."""
    if not reviewer.strip():
        raise ValueError('Enter the person who prepared this entry.')
    row = get_import(item_id, path)
    if row['status'] != 'staged' or row['rights_attested'] != 1:
        raise ValueError('This entry is not eligible for staging.')
    if not (question.strip() and answer.strip()):
        raise ValueError('Provide a question and verified candidate answer. Do not invent one from raw text.')
    if dialect not in DIALECTS:
        raise ValueError('Unknown dialect.')
    original = f'Imported from {row["source_ref"]}. {row["source_notes"]}'.strip()[:400]
    corr_id = submit_correction(question, answer, dialect, contributor=row['contributor'],
                                source_notes=original, consent=True, path=path)
    with closing(db_connection(path)) as con:
        con.execute('''UPDATE import_items SET status='submitted',correction_id=?,reviewer=?,reviewed_at=?
                       WHERE id=? AND status='staged' ''', (corr_id, reviewer.strip()[:120], utc_now(), item_id))
        con.commit()
    return corr_id


def review_import_as_reference(item_id: int, dialect: str, reviewer: str,
                               verified: bool, rights_checked: bool,
                               edited_passage: str, path: Path = DB_PATH) -> None:
    if not reviewer.strip() or not verified or not rights_checked:
        raise ValueError('Reference approval needs a reviewer, accuracy and rights/privacy checks.')
    if dialect not in DIALECTS:
        raise ValueError('Unknown dialect.')
    passage = clean(edited_passage)
    if not passage or len(passage) > MAX_REFERENCE:
        raise ValueError('Reference must contain 1–1500 characters.')
    row = get_import(item_id, path)
    if row['status'] != 'staged' or row['rights_attested'] != 1:
        raise ValueError('This entry is not pending review or lacks permission.')
    with closing(db_connection(path)) as con:
        con.execute('''UPDATE import_items SET status='approved_reference',passage=?,dialect=?,
                       reviewer=?,reviewed_at=? WHERE id=? AND status='staged' ''',
                    (passage, dialect, reviewer.strip()[:120], utc_now(), item_id))
        con.commit()


def discard_import(item_id: int, path: Path = DB_PATH) -> None:
    init_imports(path)
    with closing(db_connection(path)) as con:
        result = con.execute("UPDATE import_items SET status='discarded' WHERE id=? AND status='staged'", (item_id,))
        if not result.rowcount:
            raise ValueError('Only staged entries can be discarded.')
        con.commit()


def approved_references(path: Path = DB_PATH, limit: int = 2500) -> list[dict]:
    init_imports(path)
    with closing(db_connection(path)) as con:
        con.row_factory = sqlite3.Row
        return [dict(x) for x in con.execute('''
            SELECT id,source_name,source_ref,passage,dialect FROM import_items
            WHERE status='approved_reference' AND rights_attested=1 ORDER BY id DESC LIMIT ?''',
            (limit,))]


def relevant_references(prompt: str, dialect: str, refs: list[dict], limit: int = 3) -> list[dict]:
    words = {x for x in normalize(prompt).split() if len(x) > 2}
    if not words:
        return []
    matches = []
    for ref in refs:
        region = ref['dialect']
        if dialect not in GENERAL_DIALECTS and region not in {'All Rif dialects', dialect}:
            continue  # An 'Unspecified' excerpt is not assumed valid in every region.
        tokens = set(normalize(ref['passage']).split())
        common = len(words & tokens)
        if common:
            score = common / len(words) + common / max(1, len(tokens))
            if dialect == region:
                score += 0.2
            matches.append((score, ref))
    matches.sort(key=lambda x: -x[0])
    return [ref for _, ref in matches[:limit]]
