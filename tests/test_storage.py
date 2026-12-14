import tempfile
import unittest
from contextlib import closing
from pathlib import Path
import sqlite3
from backend import server, storage, chat

class StorageTest(unittest.TestCase):
    def test_recovery_and_backup(self):
        old_data, old_db = server.DATA, server.DB
        try:
            with tempfile.TemporaryDirectory() as path:
                server.DATA = Path(path)
                server.DB = server.DATA / "db.sqlite3"
                server.init_db()
                with closing(server.connect()) as db, db:
                    user = db.execute("INSERT INTO messages(role,content,created_at) VALUES ('user','question','now')").lastrowid
                    db.execute("INSERT INTO messages(role,content,created_at,status,reply_to) VALUES ('assistant','partial','now','streaming',?)",(user,))
                server.recover_pending()
                with closing(server.connect()) as db:
                    self.assertEqual(db.execute("SELECT status FROM messages WHERE role='assistant'").fetchone()[0],"interrupted")
                    storage.verify(db)
                self.assertEqual(chat.resume_context(server.connect,user,"partial")[-2]["content"],"partial")
                snapshot=storage.backup(server.connect,server.DATA)
                with closing(sqlite3.connect(snapshot)) as db:
                    storage.verify(db)
                    self.assertEqual(db.execute("SELECT count(*) FROM messages").fetchone()[0],2)
                self.assertEqual(storage.backup(server.connect,server.DATA),snapshot)
        finally:
            server.DATA, server.DB = old_data, old_db
