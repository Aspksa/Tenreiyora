import tempfile
import os
from unittest.mock import patch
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

class CloudSettingsTest(unittest.TestCase):
    def test_settings_lifecycle(self):
        old_data, old_db = server.DATA, server.DB
        try:
            with tempfile.TemporaryDirectory() as path:
                server.DATA = Path(path)
                server.DB = server.DATA / "test.sqlite3"
                server.init_db()
                cloud = server.cloud_settings
                with patch.object(cloud, "protect", side_effect=lambda data, decrypt=False: data[::-1]), patch.object(cloud, "catalog", return_value=["test/model"]):
                    state = cloud.action(server.connect,"key",{"key":"test-secret"})
                    self.assertTrue(state["has_key"])
                    self.assertNotIn("secret",state)
                    self.assertEqual(state["models"],["test/model"])
                    cloud.action(server.connect,"selection",{"model":"test/model"})
                    server.init_db()
                    self.assertEqual(cloud.get(server.connect)["model"],"test/model")
                    self.assertEqual(cloud.action(server.connect,"refresh",{})["model"],"test/model")
                    with self.assertRaises(cloud.SettingsError):
                        cloud.action(server.connect,"selection",{"module":"agents","model":"test/model"})
                    with self.assertRaises(cloud.SettingsError):
                        cloud.action(server.connect,"selection",{"model":"unknown"})
                    with closing(server.connect()) as db, db:
                        db.execute("DELETE FROM cloud_settings WHERE name='model'")
                        cloud.write(db, "selected", '{"chat":"test/model","agents":"different"}')
                    server.init_db()
                    self.assertEqual(cloud.get(server.connect)["model"],"test/model")
                    with closing(server.connect()) as db:
                        self.assertIsNone(db.execute("SELECT value FROM cloud_settings WHERE name='selected'").fetchone())
                    self.assertFalse(cloud.action(server.connect,"clear",{})["has_key"])
        finally:
            server.DATA, server.DB = old_data, old_db

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_dpapi_roundtrip(self):
        cloud = server.cloud_settings
        secret = b"test-secret"
        encrypted = cloud.protect(secret)
        self.assertNotEqual(encrypted,secret)
        self.assertEqual(cloud.protect(encrypted,decrypt=True),secret)

if __name__ == "__main__":
    unittest.main()
