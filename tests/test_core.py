import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from backend import server

class CoreTest(unittest.TestCase):
    def test_database_initialization_and_persistence(self):
        old_data, old_db = server.DATA, server.DB
        try:
            with tempfile.TemporaryDirectory() as path:
                server.DATA = Path(path)
                server.DB = server.DATA / "test.sqlite3"
                server.init_db()
                with closing(server.connect()) as db, db:
                    db.execute("INSERT INTO messages(role,content,created_at) VALUES (?,?,?)", ("user","test","now"))
                server.init_db()
                with closing(server.connect()) as db:
                    self.assertEqual(db.execute("SELECT content FROM messages").fetchone()[0], "test")
        finally:
            server.DATA, server.DB = old_data, old_db

if __name__ == "__main__":
    unittest.main()
