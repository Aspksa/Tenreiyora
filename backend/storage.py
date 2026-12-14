"""SQLite checks, online backup and exclusive instance lock."""
import logging
import os
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime

BACKUP_LOCK = threading.Lock()

def verify(db):
    if [row[0] for row in db.execute("PRAGMA quick_check")] != ["ok"]:
        raise RuntimeError("SQLite integrity check failed; original database left untouched.")

@contextmanager
def instance(data):
    data.mkdir(parents=True, exist_ok=True)
    with open(data / "instance.lock", "a+b") as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("Tenreiyora is already running for this data directory.") from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

def backup(connect, data, force=False):
    folder = data / "backups"
    with BACKUP_LOCK:
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f" if force else "%Y-%m-%d")
        destination = folder / ("tenreiyora-" + stamp + ".sqlite3")
        if destination.exists():
            return destination
        temp = destination.with_suffix(".tmp")
        temp.unlink(missing_ok=True)
        try:
            with closing(connect()) as source, closing(sqlite3.connect(temp)) as target:
                source.backup(target)
                verify(target)
            os.replace(temp, destination)
        finally:
            temp.unlink(missing_ok=True)
        daily = sorted(folder.glob("tenreiyora-????-??-??.sqlite3"), reverse=True)
        migration = sorted(folder.glob("tenreiyora-????-??-??_*.sqlite3"), reverse=True)
        for old in daily[7:] + migration[3:]:
            old.unlink(missing_ok=True)
        return destination

def backup_loop(connect, data, stop):
    while not stop.wait(3600):
        try:
            backup(connect, data)
        except Exception:
            logging.exception("SQLite backup failed")
