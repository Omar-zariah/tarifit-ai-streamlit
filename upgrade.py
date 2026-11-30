"""Upgrade an existing Tarifit AI folder safely, preserving local user content."""
from __future__ import annotations
import datetime
import shutil
import sqlite3
import sys
from pathlib import Path

FILES = ['app.py', 'learning.py', 'imports.py', 'study.py', 'prepare.py', 'requirements.txt',
         'README.md', 'start_windows.cmd', 'upgrade.py', 'source_finder.py', 'search_now.py', 'search_now_windows.cmd', 'schedule_daily_search.cmd']


def upgrade(target: Path, package: Path | None = None) -> Path:
    package = (package or Path(__file__).resolve().parent).resolve()
    target = target.expanduser().resolve()
    if not target.is_dir() or not (target / 'app.py').is_file():
        raise ValueError('Target must be the original Tarifit AI folder containing app.py')
    if target == package:
        raise ValueError('Choose your EXISTING chatbot project, not the new extracted v5 folder')
    if not (target / 'learning.py').exists():
        raise ValueError('The target does not look like a v2 project (missing learning.py). Install v2 first.')
    if not all((package / x).is_file() for x in FILES):
        raise ValueError('Upgrade package is incomplete. Extract the ZIP again.')

    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    backup = target / 'backup_before_v5' / timestamp
    backup.mkdir(parents=True, exist_ok=False)
    # If backing up fails, do not change the application at all.
    for file in FILES:
        old = target / file
        if old.is_file():
            dest = backup / file
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old, dest)
    if (target / 'data').is_dir():
        data_backup = backup / 'data'
        # This contains an independent snapshot of everything in the existing data folder.
        shutil.copytree(target / 'data', data_backup)
        old_db = target / 'data' / 'corrections.sqlite3'
        if old_db.exists():
            # Overwrite the raw copy with a consistent online SQLite snapshot.
            with sqlite3.connect(f'file:{old_db.as_posix()}?mode=ro', uri=True) as src:
                with sqlite3.connect(data_backup / 'corrections.sqlite3') as dst:
                    src.backup(dst)
    # Modify only program files. Never overwrite original user data, model or venv.
    applied: list[str] = []
    try:
        for file in FILES:
            shutil.copy2(package / file, target / file)
            applied.append(file)
        for file in ['test_learning.py', 'test_prepare.py', 'test_imports.py', 'test_upgrade.py', 'test_study.py', 'test_source_finder.py']:
            origin = package / 'tests' / file
            if origin.exists():
                (target / 'tests').mkdir(exist_ok=True)
                shutil.copy2(origin, target / 'tests' / file)
    except OSError:
        # Roll back application files where backup exists; remove newly added files.
        for file in applied:
            old_copy = backup / file
            if old_copy.exists():
                shutil.copy2(old_copy, target / file)
            else:
                (target / file).unlink(missing_ok=True)
        raise
    return backup


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('Usage: python upgrade.py "C:\\path\\to\\old\\tarifit_llm_starter"')
        sys.exit(2)
    try:
        backup = upgrade(Path(sys.argv[1]))
    except (ValueError, OSError, sqlite3.Error) as error:
        print('UPGRADE FAILED (no existing data deleted):', error)
        sys.exit(1)
    print('\nSUCCESS: Tarifit AI v5 installed.')
    print('Complete backup saved at:', backup)
    print('Original data/, Modelfile, and .venv remain in place.')
    print('NEXT: In the ORIGINAL project folder, run start_windows.cmd')
