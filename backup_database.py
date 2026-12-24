"""Offline/online-safe SQLite backup or restore-to-new-file; never overwrite a database."""
import argparse
import json
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing

TABLES = {'incidents', 'audit', 'samples', 'lab_states', 'log_batches', 'ingestion_keys', 'process_events'}


def snapshot(source, destination):
    source = Path(source).resolve(strict=True)
    destination = Path(destination).absolute()
    if not source.is_file():
        raise ValueError('Source must be a regular AutoHeal SQLite file.')
    if destination.exists() or destination.is_symlink():
        raise FileExistsError('Destination already exists; choose a new file.')
    if not destination.parent.is_dir():
        raise FileNotFoundError('Destination directory must already exist.')
    with TemporaryDirectory(prefix='.autoheal-backup-', dir=destination.parent) as directory:
        temporary = Path(directory) / 'snapshot.db'
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True, timeout=10)) as original:
            with closing(sqlite3.connect(temporary)) as target:
                original.backup(target)
                result = target.execute('PRAGMA integrity_check').fetchall()
                if result != [('ok',)]:
                    raise ValueError('SQLite integrity check failed.')
                tables = {row[0] for row in target.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not TABLES.issubset(tables):
                    raise ValueError('Source is not an initialized AutoHeal database.')
                counts = {table: target.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in sorted(TABLES)}
        # Windows rename refuses an existing target; POSIX rename would overwrite,
        # so use an atomic hard link there. Both publish only the verified file.
        if os.name == 'nt':
            temporary.rename(destination)
        else:
            temporary.chmod(0o600)
            os.link(temporary, destination)
    return {'integrity': 'ok', 'rows': counts, 'bytes': destination.stat().st_size}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Existing AutoHeal SQLite database or backup')
    parser.add_argument('destination', type=Path, help='New backup or restored database file')
    args = parser.parse_args()
    print(json.dumps(snapshot(args.source, args.destination), indent=2))
