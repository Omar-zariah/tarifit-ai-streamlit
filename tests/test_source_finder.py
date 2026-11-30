"""Offline source finder tests: never access the actual internet."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from source_finder import (
    canonical_url, save_candidates, list_sources, get_source,
    search_huggingface, discover_dataset_files, discover_page_files,
    import_candidate, update_status, request_public, FetchError,
)
from study import list_books
from imports import list_imports

class FakeJsonResp:
    def __init__(self, value):
        self.value = value
    def raise_for_status(self):
        pass
    def json(self):
        return self.value

class FakeSession:
    def __init__(self, value):
        self.value=value
    def get(self,*args,**kwargs):
        return FakeJsonResp(self.value)

class FakeByteResponse:
    status_code = 200
    headers = {'Content-Type': 'text/plain'}
    def __init__(self, blocks):
        self.blocks = blocks
    def raise_for_status(self):
        pass
    def __enter__(self):
        return self
    def __exit__(self,*args):
        return False
    def iter_content(self, chunk_size=32768):
        return iter(self.blocks)

class FakeByteSession:
    def __init__(self, data):
        self.data=data
    def get(self,*args,**kwargs):
        return FakeByteResponse(self.data)

class SourceFinderTests(unittest.TestCase):
    def test_rejects_local_urls_and_invalid_schemes(self):
        for url in ('http://127.0.0.1/private','http://localhost:8080','http://10.0.0.1/a',
                    'http://169.254.169.254/', 'file:///etc/passwd','https://example.local/a',
                    'http://[::1]/a', 'http://example.org:8000/a', 'https://user:pass@example.com/a'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                canonical_url(url)
        self.assertEqual(canonical_url('https://Example.org/file.txt#fragment'), 'https://example.org/file.txt')

    def test_source_db_deduplicates_and_preserves_review_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp)/'data'/'db.sqlite3'
            first = save_candidates([{'title':'Tarifit book', 'url':'https://example.org/one.pdf'},
                                     {'title':'Local address','url':'http://127.0.0.1/secrets'}],db)
            self.assertEqual((first['new'],first['rejected']),(1,1))
            identifier = list_sources(path=db)[0]['id']
            update_status(identifier,'indexed',doc_id=3,path=db)
            again = save_candidates([{'title':'New title','url':'https://example.org/one.pdf'}],db)
            self.assertEqual(again['existing'],1)
            self.assertEqual(get_source(identifier,db)['status'],'indexed')
            self.assertEqual(get_source(identifier,db)['library_doc_id'],3)

    def test_hub_api_search_not_marked_training_approved(self):
        items=[{'id':'someone/tarifit', 'cardData':{'license':'cc-by-4.0'},'description':'Latin script'},
               {'id':'someone/french', 'description':'French'}]
        results = search_huggingface(['tarifit'],session=FakeSession(items))
        self.assertEqual(len(results),1)
        self.assertEqual(results[0]['license_info'],'cc-by-4.0')
        self.assertEqual(results[0]['source_type'],'dataset')

    def test_hf_file_list_limits_extensions_and_size(self):
        items=[{'path':'data/examples.csv','type':'file','size':550},
               {'path':'data/huge.pdf','type':'file','size':15_000_000},
               {'path':'data/audio.wav','type':'file','size':100},
               {'path':'docs/book.txt','type':'file','size':140}]
        results=discover_dataset_files('https://huggingface.co/datasets/reader/tarifit',session=FakeSession(items))
        self.assertEqual(len(results),2)
        self.assertTrue(results[0]['url'].endswith('data/examples.csv'))

    @patch('source_finder.request_public')
    def test_page_link_discovery_is_one_level(self, fetch):
        fetch.return_value=(b'<html><a href="/books/tarifit.pdf">PDF</a><a href="/home">Home</a></html>',
                            'https://example.org/resources','text/html')
        found=discover_page_files('https://example.org/resources')
        self.assertEqual(len(found),1)
        self.assertEqual(found[0]['url'],'https://example.org/books/tarifit.pdf')
        fetch.assert_called_once()

    @patch('source_finder.request_public')
    def test_book_requires_rights_and_stays_unverified_reference(self, fetch):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'data'/'db.sqlite3'
            save_candidates([{'url':'https://example.org/book.txt','title':'Tarifit book','source_type':'file'}],db)
            source_id=list_sources(path=db)[0]['id']
            with self.assertRaises(ValueError):
                import_candidate(source_id,dialect='Nador / Ayt Nsar',rights_attested=False,path=db)
            fetch.assert_not_called()
            fetch.return_value=(b'Tarifit sample paragraph. Azul. This text comes from a source and is only a reference.',
                                'https://example.org/book.txt','text/plain')
            result=import_candidate(source_id,dialect='Nador / Ayt Nsar',rights_attested=True,path=db)
            self.assertEqual(result['status'],'indexed')
            self.assertEqual(len(list_books(db)),1)
            self.assertEqual(get_source(source_id,db)['status'],'indexed')
            with self.assertRaises(ValueError):
                import_candidate(source_id,dialect='Nador / Ayt Nsar',rights_attested=True,path=db)

    @patch('source_finder.request_public')
    def test_csv_is_staged_not_approved(self, fetch):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'data'/'db.sqlite3'
            save_candidates([{'url':'https://example.org/phrases.csv','title':'Tarifit data','source_type':'file'}],db)
            source_id=list_sources(path=db)[0]['id']
            fetch.return_value=(b'question,answer,dialect\nHello?,Azul,Nador\n',
                                'https://example.org/phrases.csv','text/csv')
            outcome=import_candidate(source_id,dialect='Unspecified',rights_attested=True,path=db)
            self.assertEqual(outcome['status'],'staged')
            self.assertEqual(len(list_imports('staged',path=db)),1)
            self.assertEqual(list_imports('staged',path=db)[0]['dialect'],'Nador / Ayt Nsar')

    @patch('source_finder.validate_public_dns')
    def test_download_size_is_hard_limited(self, dns):
        data=[b'abcd',b'efgh']
        with self.assertRaises(FetchError):
            request_public('https://example.org/a.txt',max_bytes=6,session=FakeByteSession(data))

if __name__=='__main__':
    unittest.main()
