"""Scheduled/command-line discovery. Saves candidate links only, never downloads files.

Use: .venv\\Scripts\\python.exe search_now.py
"""
from source_finder import search_web, search_huggingface, save_candidates, seed_sources
from datetime import datetime

if __name__ == '__main__':
    print('Tarifit AI online source search:', datetime.now().isoformat(timespec='seconds'))
    seed_sources()
    candidates = []
    for description, func in (('Web', lambda: search_web(max_results=3)),
                              ('Hugging Face', lambda: search_huggingface(max_results=8))):
        try:
            data = func()
            print(f'{description}: {len(data)} candidate links found')
            candidates.extend(data)
        except Exception as e:
            print(f'{description}: unavailable — {e}')
    counts = save_candidates(candidates)
    print('Saved:', counts)
    print('Open localhost:8501 > Find Tarifit data online to review.')
