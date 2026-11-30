"""Cautious online Tarifit source discovery and reviewed importing.

Search finds links, *not* training data. No automated approval or fine-tuning.
Network calls are bounded, avoid nonpublic addresses and do not crawl recursively.
The caller must attest usage rights before downloading/indexing any source.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote, quote
from urllib import robotparser
import hashlib
import ipaddress
import json
import re
import socket
import sqlite3

import requests

from learning import DB_PATH, DIALECTS, utc_now, init_db
from study import add_book, _HTMLText
from imports import parse_uploaded, stage_import

USER_AGENT = 'TarifitLanguageResearch/1.0 (local educational source finder; one-at-a-time)' 
HEADERS = {'User-Agent': USER_AGENT, 'Accept': 'text/html,application/pdf,text/plain,*/*;q=0.5'}
MAX_DOWNLOAD_BYTES = 12 * 1024 * 1024
MAX_WEB_RESULTS = 35
MAX_DATASET_FILES = 80
FILE_SUFFIXES = {'.pdf', '.txt', '.md', '.docx', '.epub', '.csv', '.xlsx', '.json', '.jsonl'}
BOOK_SUFFIXES = {'.pdf', '.txt', '.md', '.docx', '.epub'}
IMPORT_SUFFIXES = FILE_SUFFIXES - BOOK_SUFFIXES
RELEVANCE = re.compile(r'(tarifit|tarifiyt|tarifyt|riffian|rifain|rifia|rifiy|ⵜⴰⵔⵉⴼⵉⵜ|rifeñ|rifi[fn]|tamazight.{0,35}rif|berber.{0,35}rif)', re.I)
WEB_QUERIES = [
    'Tarifit Riffian Latin text PDF book',
    'Tarifit rifain dialogues conversation corpus',
    'Tarifit amazigh dictionnaire livre pdf',
    'Tarifit stories texts Riffian Latin script',
    'tarifit dataset corpus sentences github',
    'tarifiyt grammar vocabulary pdf',
]
HUB_QUERIES = ['tarifit', 'tarifiyt', 'riffian', 'rifain']

SEEDS = [
    ('Tarifit workbooks and literature — Adrar', 'https://adrar.org/downloads/'),
    ('Tarifit documents — Amyaz', 'https://amyaz.fr/documentation/'),
    ('Riffian literature and translations — SOAS', 'https://mulosige.soas.ac.uk/resources/translations/translations-essays/amazigh-literature-translation/riffian-literature/'),
    ('Tarifit (Latin script) literature', 'https://ebible.org/details.php?id=rifl'),
]

class FetchError(ValueError):
    pass


def canonical_url(url: str) -> str:
    url = str(url).strip()
    p = urlsplit(url)
    if p.scheme.lower() not in ('https', 'http') or not p.hostname:
        raise ValueError('Only public http(s) links are supported.')
    if p.username or p.password or p.port not in (None, 80, 443):
        raise ValueError('URLs with credentials or unusual ports are not supported.')
    host = p.hostname.lower().rstrip('.')
    if not host or host in ('localhost',) or host.endswith(('.localhost','.local','.internal','.test','.invalid')):
        raise ValueError('Local or private host URLs are not supported.')
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if '.' not in host or any(c.isspace() for c in host):
            raise ValueError('Invalid public hostname.')
    else:
        if not ip.is_global:
            raise ValueError('Non-public IP address is blocked.')
    netloc = host + (f':{p.port}' if p.port else '')
    return urlunsplit((p.scheme.lower(), netloc, p.path or '/', p.query, ''))


def validate_public_dns(url: str) -> None:
    """Best-effort SSRF prevention; revalidated for each redirect."""
    host = urlsplit(canonical_url(url)).hostname
    assert host is not None
    try:
        addresses = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError(f'Cannot resolve source hostname: {exc}') from exc
    if not addresses:
        raise FetchError('No public address for host.')
    for record in addresses:
        addr = record[4][0]
        if not ipaddress.ip_address(addr).is_global:
            raise FetchError('Source resolves to a non-public IP address. Blocked for local network safety.')


def request_public(url: str, max_bytes: int = MAX_DOWNLOAD_BYTES, *, session=None,
                   content_only: bool = True) -> tuple[bytes, str, str]:
    """Stream downloaded bytes with bounded size; validate every redirect."""
    url = canonical_url(url)
    session = session or requests
    for _ in range(5):
        validate_public_dns(url)
        try:
            with session.get(url, headers=HEADERS, timeout=(8, 20), allow_redirects=False, stream=True) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    next_url = response.headers.get('Location')
                    if not next_url:
                        raise FetchError('Redirect did not include a URL.')
                    url = canonical_url(urljoin(url, next_url))
                    continue
                response.raise_for_status()
                length = response.headers.get('Content-Length', '')
                if length.isdigit() and int(length) > max_bytes:
                    raise FetchError('Source exceeds download size limit (12 MB).')
                output = bytearray()
                for block in response.iter_content(chunk_size=32768):
                    output.extend(block)
                    if len(output) > max_bytes:
                        raise FetchError('Source exceeds download size limit (12 MB).')
                return bytes(output), url, response.headers.get('Content-Type', '').split(';')[0].strip().lower()
        except requests.RequestException as exc:
            raise FetchError(f'Online request failed: {exc}') from exc
    raise FetchError('Too many redirects.')


def infer_suffix(url: str, content_type: str = '', payload: bytes = b'') -> str:
    path = unquote(urlsplit(url).path).lower()
    suffix = Path(path).suffix
    if suffix in FILE_SUFFIXES:
        return suffix
    if payload.startswith(b'%PDF-') or content_type == 'application/pdf':
        return '.pdf'
    if content_type.startswith('text/plain'):
        return '.txt'
    if content_type in ('application/epub+zip',):
        return '.epub'
    if content_type.startswith('text/html'):
        return '.html'
    if content_type in ('text/csv', 'application/csv'):
        return '.csv'
    if content_type in ('application/json', 'application/x-ndjson'):
        return '.json'
    return suffix or '.html'


def init_sources(path: Path = DB_PATH) -> None:
    init_db(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.execute('''CREATE TABLE IF NOT EXISTS source_candidates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            snippet TEXT NOT NULL DEFAULT '',
            origin TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'webpage',
            license_info TEXT NOT NULL DEFAULT 'Unknown — verify rights',
            status TEXT NOT NULL DEFAULT 'discovered' CHECK(status IN ('discovered','indexed','staged','skipped','failed')),
            dialect TEXT NOT NULL DEFAULT 'Unspecified',
            added_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            last_error TEXT NOT NULL DEFAULT '',
            imported_count INTEGER NOT NULL DEFAULT 0,
            library_doc_id INTEGER
        )''')
        db.execute('CREATE INDEX IF NOT EXISTS idx_sources_status ON source_candidates(status)')
        db.commit()


def save_candidates(rows: list[dict], path: Path = DB_PATH) -> dict:
    init_sources(path)
    fresh = 0
    duplicates = 0
    rejected = 0
    with closing(sqlite3.connect(path, timeout=10)) as db:
        for row in rows:
            try:
                url = canonical_url(row['url'])
            except (ValueError, KeyError):
                rejected += 1
                continue
            title = str(row.get('title', url)).strip()[:260]
            snippet = str(row.get('snippet', '')).strip()[:850]
            source_type = str(row.get('source_type','webpage'))[:30]
            origin = str(row.get('origin','web'))[:40]
            license_info = str(row.get('license_info','Unknown — verify rights'))[:180]
            result = db.execute('''INSERT OR IGNORE INTO source_candidates
                (url,title,snippet,origin,source_type,license_info,added_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?)''',
                (url,title,snippet,origin,source_type,license_info,utc_now(),utc_now()))
            if result.rowcount:
                fresh += 1
            else:
                duplicates += 1
                # Do not re-label indexed files or overwrite user actions.
                db.execute('''UPDATE source_candidates SET title=?,snippet=?,license_info=?, updated_at=?
                              WHERE url=? AND status='discovered' ''',
                           (title,snippet,license_info,utc_now(),url))
        db.commit()
    return {'new':fresh, 'existing':duplicates, 'rejected':rejected}


def list_sources(status: str = 'all', limit: int = 300, path: Path = DB_PATH) -> list[dict]:
    init_sources(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        if status == 'all':
            query = 'SELECT * FROM source_candidates ORDER BY id DESC LIMIT ?'
            params = (min(max(1,limit),1000),)
        elif status in ('discovered','indexed','staged','skipped','failed'):
            query = 'SELECT * FROM source_candidates WHERE status=? ORDER BY id DESC LIMIT ?'
            params = (status,min(max(1,limit),1000))
        else:
            raise ValueError('Invalid source status filter.')
        return [dict(row) for row in db.execute(query,params)]


def get_source(source_id: int, path: Path = DB_PATH) -> dict:
    init_sources(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT * FROM source_candidates WHERE id=?',(source_id,)).fetchone()
        if row is None:
            raise ValueError('Source not found.')
        return dict(row)


def update_status(source_id: int, status: str, error: str = '', doc_id=None,
                  imported_count: int = 0, path: Path = DB_PATH) -> None:
    if status not in ('discovered', 'indexed', 'staged', 'skipped', 'failed'):
        raise ValueError('Invalid source status.')
    init_sources(path)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.execute('''UPDATE source_candidates SET status=?, updated_at=?,last_error=?,library_doc_id=?,imported_count=? WHERE id=?''',
                   (status, utc_now(), error[:700], doc_id, imported_count, source_id))
        db.commit()


def seed_sources(path: Path = DB_PATH) -> dict:
    return save_candidates([{'title':title,'url':url,'origin':'curated', 'source_type':'webpage'} for title,url in SEEDS],path)


def search_web(queries: list[str] | None = None, max_results: int = 5) -> list[dict]:
    """Optional independent metasearch service; can rate-limit or fail."""
    try:
        from ddgs import DDGS
    except ImportError as exc:
        raise RuntimeError('Search package ddgs is missing. Run pip install -r requirements.txt') from exc
    queries = (queries or WEB_QUERIES)[:6]
    max_results = min(max(1,int(max_results)), 8)
    found = []
    errors = []
    for query in queries:
        if not query.strip():
            continue
        try:
            results = DDGS(timeout=15).text(query, max_results=max_results)
            for r in (results or []):
                if len(found) >= MAX_WEB_RESULTS:
                    break
                title, snippet = str(r.get('title','')), str(r.get('body',''))
                url = str(r.get('href',r.get('url','')))
                # Queries are focused, but public result pages can be off topic.
                if not (RELEVANCE.search(title+' '+snippet+' '+url) or 'tarifit' in query.lower()):
                    continue
                try:
                    url = canonical_url(url)
                except ValueError:
                    continue
                found.append({'title':title or url,'url':url,'snippet':snippet,
                              'origin':'web search','source_type':'file' if infer_suffix(url) in FILE_SUFFIXES else 'webpage'})
        except Exception as exc:
            errors.append(f'{query}: {type(exc).__name__}: {exc}')
    if errors and not found:
        raise RuntimeError('Web search unavailable. Try again later or use Hugging Face search. '+errors[0][:220])
    return found[:MAX_WEB_RESULTS]


def search_huggingface(terms: list[str] | None = None, max_results: int = 12, *, session=None) -> list[dict]:
    session = session or requests
    results = []
    errors = []
    for term in (terms or HUB_QUERIES)[:5]:
        try:
            resp = session.get('https://huggingface.co/api/datasets',
                               params={'search':term, 'limit':min(30,max(1,max_results)), 'full':'true'},
                               headers=HEADERS, timeout=(8,20))
            resp.raise_for_status()
            datasets = resp.json()
            if not isinstance(datasets,list):
                raise RuntimeError('Hub returned an unexpected response.')
            for item in datasets:
                repo = str(item.get('id',''))
                if not repo or not RELEVANCE.search(repo+' '+str(item.get('description',''))+' '+str(item.get('cardData',''))):
                    continue
                license_tag = item.get('cardData') or {}
                if not isinstance(license_tag,dict):
                    license_tag = {}
                license_info = str(license_tag.get('license') or 'Unknown — check dataset card and underlying sources')
                results.append({'title':repo, 'url':f'https://huggingface.co/datasets/{repo}',
                                'snippet':str(item.get('description',''))[:400], 'origin':'Hugging Face',
                                'source_type':'dataset', 'license_info':license_info})
        except (requests.RequestException, ValueError, TypeError) as exc:
            errors.append(f'{term}: {exc}')
    if errors and not results:
        raise RuntimeError('Hugging Face dataset search failed: '+errors[0][:220])
    seen = set()
    unique = []
    for item in results:
        if item['url'] not in seen:
            unique.append(item)
            seen.add(item['url'])
    return unique[:80]


def dataset_repo(url: str) -> str:
    parts = urlsplit(canonical_url(url))
    if parts.hostname != 'huggingface.co':
        raise ValueError('This is not a Hugging Face dataset URL.')
    matches = re.fullmatch(r'/datasets/([^/]+)/([^/]+)/?', parts.path)
    if not matches:
        raise ValueError('Select a dataset landing page, not an individual file.')
    return '/'.join(matches.groups())


def discover_dataset_files(dataset_url: str, *, session=None) -> list[dict]:
    repo = dataset_repo(dataset_url)
    session = session or requests
    url = f'https://huggingface.co/api/datasets/{repo}/tree/main'
    response = session.get(url, params={'recursive':'true', 'expand':'false'},headers=HEADERS, timeout=(8,20))
    response.raise_for_status()
    files = response.json()
    if not isinstance(files, list):
        raise ValueError('Hugging Face file listing returned an unexpected format.')
    out = []
    for f in files:
        path = str(f.get('path',''))
        suffix = Path(path).suffix.lower()
        size = f.get('size', None)
        if f.get('type') not in ('file', None) or suffix not in FILE_SUFFIXES:
            continue
        if isinstance(size, (int,float)) and size > MAX_DOWNLOAD_BYTES:
            continue
        if path.lower().startswith(('.git','readme','license')) or len(out) >= MAX_DATASET_FILES:
            continue
        safe_path = quote(path,safe='/')
        out.append({'title':f'{repo} / {path}',
                    'url':f'https://huggingface.co/datasets/{repo}/resolve/main/{safe_path}',
                    'snippet':f'File from {repo} · {size} bytes' if size is not None else f'File from {repo}',
                    'origin':'HF dataset file', 'source_type':'file'})
    return out


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self._current = None
    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            info = dict(attrs)
            self._current = info.get('href','')
            if self._current:
                # Include icon-only download buttons as well as labeled links.
                self.links.append((self._current, info.get('title') or info.get('aria-label') or ''))
    def handle_data(self, data):
        if self._current and data.strip() and self.links:
            self.links[-1] = (self._current, data.strip()[:180])
    def handle_endtag(self, tag):
        if tag == 'a':
            self._current = None


def discover_page_files(page_url: str) -> list[dict]:
    """Visit only the selected page, collect matching direct download links. No recursive crawl."""
    data, final_url, mime = request_public(page_url, max_bytes=2_000_000)
    if not mime.startswith('text/html') and b'<html' not in data[:1000].lower():
        raise ValueError('Selected URL is not an HTML page. Use Download & index for direct files.')
    parser = _Links()
    parser.feed(data.decode('utf-8',errors='replace'))
    found = []
    seen = set()
    for href, title in parser.links:
        try:
            full = canonical_url(urljoin(final_url,href))
        except ValueError:
            continue
        if full in seen or infer_suffix(full) not in FILE_SUFFIXES:
            continue
        seen.add(full)
        found.append({'title':title or Path(urlsplit(full).path).name, 'url':full,
                      'snippet':f'Found on {final_url}', 'origin':'Page links', 'source_type':'file'})
        if len(found) >= 50:
            break
    return found


def read_webpage_as_text(payload: bytes) -> bytes:
    parser = _HTMLText()
    parser.feed(payload.decode('utf-8', errors='replace'))
    text = parser.text().strip()
    if len(text) < 100:
        raise ValueError('Page has too little readable text; choose a PDF/TXT source instead.')
    return text.encode('utf-8')


def import_candidate(source_id: int, *, dialect: str, rights_attested: bool,
                     as_webpage: bool = False, path: Path = DB_PATH) -> dict:
    """Only explicit local user action can index downloaded content.

    Dataset file examples are STAGED, never automatically approved.
    All document chunks are marked unverified and opt-in for chat.
    """
    if not rights_attested:
        raise ValueError('Confirm that you have the right to use this material locally.')
    if dialect not in DIALECTS:
        raise ValueError('Choose a valid Rif dialect or Unspecified.')
    source = get_source(source_id, path)
    if source['status'] in ('indexed','staged'):
        raise ValueError('This source was already imported. See its existing entry.')
    if source['source_type'] == 'dataset':
        raise ValueError('For datasets, click Find files first and select a downloadable file.')
    try:
        data, url, mime = request_public(source['url'])
    except (ValueError, requests.RequestException) as exc:
        update_status(source_id, 'failed', error=str(exc), path=path)
        raise
    suffix = infer_suffix(url,mime,data)
    if suffix == '.html':
        if not as_webpage:
            raise ValueError('This is an HTML webpage; select Read this webpage or Find downloadable files.')
        data = read_webpage_as_text(data)
        suffix = '.txt'
    if suffix not in FILE_SUFFIXES:
        raise ValueError('Unsupported file format; choose PDF, TXT, MD, DOCX, EPUB, CSV, XLSX, JSON or JSONL.')
    name = re.sub(r'[^A-Za-z0-9._-]+','_',Path(unquote(urlsplit(url).path)).stem)[:85] or 'online_source'
    domain = re.sub(r'[^A-Za-z0-9._-]+','_',urlsplit(url).hostname or 'web')[:45]
    filename = f'{domain}_{name}{suffix}'
    try:
        if suffix in BOOK_SUFFIXES:
            outcome = add_book(filename, data, dialect, permission=True, path=path)
            update_status(source_id, 'indexed',doc_id=outcome['id'], imported_count=outcome['chunks'],path=path)
            return {'status':'indexed', 'count':outcome['chunks'], 'duplicate':outcome['duplicate'], 'name':filename}
        rows = parse_uploaded(filename,data,dialect)
        outcome = stage_import(rows, filename, contributor=f'Web source: {source["url"]}'[:120], rights_attested=True,path=path)
        update_status(source_id,'staged', imported_count=outcome['imported'],path=path)
        return {'status':'staged', 'count':outcome['imported'], 'duplicate':False, 'name':filename}
    except Exception as exc:
        update_status(source_id,'failed', error=str(exc),path=path)
        raise
