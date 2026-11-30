"""Local, unverified document reading / retrieval for Tarifit AI.

These documents are *reference context only*, never trusted supervised training examples.
Reading files does NOT update Ollama weights. All state is in data/corrections.sqlite3.
"""
from __future__ import annotations

import hashlib
import io
import re
import sqlite3
import zipfile
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path

from learning import DB_PATH, DIALECTS, init_db, normalize, utc_now

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_PAGES = 450
MAX_CHUNKS = 3000
MAX_UNCOMPRESSED_EPUB = 40 * 1024 * 1024
MAX_CHARS = 2_000_000
CHUNK_SIZE = 1050
CHUNK_OVERLAP = 135


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skips = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('style', 'script', 'svg'):
            self.skips += 1
        if not self.skips and tag in ('p','div','h1','h2','h3','h4','li','br'):
            self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in ('style', 'script', 'svg'):
            self.skips = max(0, self.skips-1)
        if not self.skips and tag in ('p','div','li'):
            self.parts.append('\n')
    def handle_data(self, data):
        if not self.skips:
            self.parts.append(data)
    def text(self):
        return ''.join(self.parts)


def _chunk(text: str, location: str) -> list[dict]:
    """Overlapping, bounded chunks. Keep source-page metadata for attribution."""
    text = re.sub(r'\s+', ' ', text.replace('\x00', ' ')).strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            cut = text.rfind(' ', start + CHUNK_SIZE // 2, end)
            if cut > start:
                end = cut
        part = text[start:end].strip()
        if part:
            chunks.append({'location': location, 'passage': part})
        if end >= len(text):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return chunks


def _epub_sections(payload: bytes) -> list[tuple[str,str]]:
    """Extract HTML/XHTML chapters only; no remote resources or scripts are loaded."""
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            members = z.infolist()
            if len(members) > 2000 or sum(x.file_size for x in members) > MAX_UNCOMPRESSED_EPUB:
                raise ValueError('EPUB is too large to process safely. Split it first.')
            pages = [x for x in members if x.filename.casefold().endswith(('.html','.xhtml','.htm')) and not x.is_dir()]
            if len(pages) > MAX_PAGES:
                raise ValueError('EPUB has too many chapters/files. Split it first.')
            sections = []
            for p in pages:
                if p.file_size > 2_000_000:
                    raise ValueError('Oversized EPUB chapter. Split it first.')
                html = z.read(p).decode('utf-8-sig', errors='replace')
                parser = _HTMLText()
                parser.feed(html)
                body = parser.text()
                if body.strip():
                    sections.append((p.filename, body))
            return sections
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError(f'Invalid EPUB file: {exc}') from exc


def extract_book(filename: str, payload: bytes) -> list[dict]:
    """Extract passages, page/chapter locations; no model calls and no claims of correctness."""
    if not payload:
        raise ValueError('The file is empty.')
    if len(payload) > MAX_FILE_BYTES:
        raise ValueError('File is over 20 MB. Split into smaller documents.')
    suffix = Path(filename).suffix.casefold()
    sections: list[tuple[str,str]] = []
    if suffix == '.pdf':
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(payload), strict=False)
            if reader.is_encrypted:
                raise ValueError('Password-protected PDFs are not supported.')
            if len(reader.pages) > MAX_PAGES:
                raise ValueError('PDF exceeds 450 pages; split it into smaller files.')
            for idx, page in enumerate(reader.pages, start=1):
                content = page.extract_text() or ''
                if content.strip():
                    sections.append((f'page {idx}', content))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f'PDF extraction failed: {exc}') from exc
        if not sections:
            raise ValueError('No selectable text in PDF. Scanned PDF images need OCR first.')
    elif suffix in ('.txt','.md'):
        from imports import decode_bytes
        sections = [('text', decode_bytes(payload))]
    elif suffix == '.docx':
        from docx import Document
        try:
            doc = Document(io.BytesIO(payload))
            for idx, para in enumerate(doc.paragraphs, 1):
                if para.text.strip():
                    sections.append((f'paragraph {idx}', para.text))
            for idx, table in enumerate(doc.tables, 1):
                for row_num, row in enumerate(table.rows, 1):
                    content = ' | '.join(cell.text for cell in row.cells)
                    if content.strip():
                        sections.append((f'table {idx}, row {row_num}', content))
        except Exception as exc:
            raise ValueError(f'Cannot read DOCX: {exc}') from exc
    elif suffix == '.epub':
        sections = _epub_sections(payload)
    else:
        raise ValueError('Reading library supports PDF, TXT, MD, DOCX and EPUB.')
    if not sections:
        raise ValueError('No readable text was found in the document.')
    char_count = sum(len(t) for _, t in sections)
    if char_count > MAX_CHARS:
        raise ValueError('The extracted text is too long; split the document.')
    result = []
    for location, body in sections:
        result.extend(_chunk(body, location))
        if len(result) > MAX_CHUNKS:
            raise ValueError('More than 3000 passages; split the document into smaller files.')
    if not result:
        raise ValueError('No readable text passages were found.')
    return result


def init_study(path: Path = DB_PATH):
    init_db(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.execute('''CREATE TABLE IF NOT EXISTS study_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            digest TEXT NOT NULL,
            filename TEXT NOT NULL,
            dialect TEXT NOT NULL,
            created_at TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            attested INTEGER NOT NULL DEFAULT 1,
            chunk_count INTEGER NOT NULL,
            characters INTEGER NOT NULL,
            UNIQUE(digest,dialect)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS study_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL REFERENCES study_documents(id) ON DELETE CASCADE,
            location TEXT NOT NULL,
            passage TEXT NOT NULL
        )''')
        db.execute('CREATE INDEX IF NOT EXISTS idx_study_chunks_doc ON study_chunks(document_id)')
        try:
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS study_search USING fts5(passage,content='study_chunks',content_rowid='id')")
            db.execute('CREATE TRIGGER IF NOT EXISTS study_chunks_ai AFTER INSERT ON study_chunks BEGIN INSERT INTO study_search(rowid,passage) VALUES(new.id,new.passage); END')
            db.execute("CREATE TRIGGER IF NOT EXISTS study_chunks_ad AFTER DELETE ON study_chunks BEGIN INSERT INTO study_search(study_search,rowid,passage) VALUES('delete',old.id,old.passage); END")
        except sqlite3.OperationalError as e:
            if 'fts5' not in str(e).lower():
                raise
        db.commit()


def add_book(filename: str, payload: bytes, dialect: str, permission: bool, path: Path = DB_PATH) -> dict:
    if not permission:
        raise ValueError('Confirm you have permission to use the book as a local reference.')
    if dialect not in DIALECTS:
        raise ValueError('Unknown dialect.')
    # Parse and validate before writing anything to the database.
    passages = extract_book(filename, payload)
    digest = hashlib.sha256(payload).hexdigest()
    safe_name = filename.replace('\\','/').split('/')[-1][:240]
    init_study(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.execute('PRAGMA foreign_keys = ON')
        existing = db.execute('SELECT id FROM study_documents WHERE digest=? AND dialect=?',(digest,dialect)).fetchone()
        if existing:
            return {'id':existing[0], 'chunks':0, 'duplicate':True}
        try:
            c = db.execute('''INSERT INTO study_documents
                (digest,filename,dialect,created_at,active,attested,chunk_count,characters)
                VALUES (?,?,?,?,1,1,?,?)''',(digest,safe_name,dialect,utc_now(),len(passages),sum(len(p['passage']) for p in passages)))
            book_id = c.lastrowid
            db.executemany('INSERT INTO study_chunks(document_id,location,passage) VALUES(?,?,?)',
                           [(book_id,r['location'],r['passage']) for r in passages])
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {'id':book_id, 'chunks':len(passages), 'duplicate':False}


def list_books(path: Path = DB_PATH) -> list[dict]:
    init_study(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute('SELECT id,filename,dialect,created_at,active,chunk_count,characters FROM study_documents ORDER BY id DESC')]


def set_book_active(book_id: int, active: bool, path: Path = DB_PATH) -> None:
    init_study(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        c = db.execute('UPDATE study_documents SET active=? WHERE id=?',(int(active),book_id))
        if not c.rowcount:
            raise ValueError('Book not found.')
        db.commit()


def delete_book(book_id: int, path: Path = DB_PATH) -> None:
    init_study(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.execute('PRAGMA foreign_keys = ON')
        c = db.execute('DELETE FROM study_documents WHERE id=?',(book_id,))
        if not c.rowcount:
            raise ValueError('Book not found.')
        db.commit()


STOPWORDS = {'the','and','for','are','what','how','does','that','this','with','from',
             'can','you','say','mean','about','please','give','into','translate','tarifit',
             'rif','riffian','language','book','dans','les','des','une','est','pour','comment','que','sur','de','du'}


def search_books(query: str, dialect: str, limit: int = 4, book_id: int | None = None,
                 path: Path = DB_PATH) -> list[dict]:
    if dialect not in DIALECTS:
        raise ValueError('Unknown dialect.')
    init_study(path)
    tokens = [x for x in normalize(query).split() if len(x) >= 2 and x not in STOPWORDS][:12]
    if not tokens:
        return []
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        # Cross-dialect sources are not silently labeled as universal.
        where = ['d.active=1']
        args: list = []
        if book_id is not None:
            where.append('d.id=?')
            args.append(book_id)
        elif dialect not in ('All Rif dialects','Unspecified'):
            where.append("d.dialect IN (?, 'All Rif dialects', 'Unspecified')")
            args.append(dialect)
        # All general searches may match any dialect but preserve labels in results.
        sql_where = ' AND '.join(where)
        try:
            # Only alphanumeric tokens are used, never raw user-supplied FTS syntax.
            search = ' OR '.join('"' + re.sub(r'[^\w]', '', token) + '"' for token in tokens)
            rows = db.execute(f'''SELECT c.location,c.passage,d.filename,d.dialect,d.id AS document_id,
                                      bm25(study_search) AS score
                                 FROM study_search JOIN study_chunks c ON c.id=study_search.rowid
                                 JOIN study_documents d ON d.id=c.document_id
                                 WHERE study_search MATCH ? AND {sql_where}
                                 ORDER BY score LIMIT ?''', [search, *args, limit * 10]).fetchall()
            found = [dict(row) for row in rows]
        except sqlite3.OperationalError as exc:
            if 'no such table' not in str(exc).lower():
                raise
            found = []
            for r in db.execute(f'''SELECT c.location,c.passage,d.filename,d.dialect,d.id AS document_id
                                   FROM study_chunks c JOIN study_documents d ON d.id=c.document_id
                                   WHERE {sql_where} LIMIT 15000''', args):
                row = dict(r)
                matches = sum(1 for word in tokens if word in normalize(row['passage']).split())
                if matches:
                    row['score'] = -matches
                    found.append(row)
            found.sort(key=lambda r:r['score'])
        # Prefer snippets matching several terms, then the FTS score.
        found.sort(key=lambda r:(-sum(token in set(normalize(r['passage']).split()) for token in tokens), r['score']))
        return found[:max(1,min(limit,10))]


def book_excerpt(book_id: int, limit: int = 3, path: Path = DB_PATH) -> list[dict]:
    """Use for preview only; not a summary of the whole book."""
    init_study(path)
    with closing(sqlite3.connect(path,timeout=10)) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute('''SELECT c.location,c.passage,d.filename,d.dialect,d.id as document_id
                 FROM study_chunks c JOIN study_documents d ON d.id=c.document_id
                 WHERE d.id=? ORDER BY c.id LIMIT ?''',(book_id,max(1,min(limit,10))))]
