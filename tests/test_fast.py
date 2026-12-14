import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from backend import server, chat, context_window, response_cache, transport

class FastTests(unittest.TestCase):
    def tearDown(self):
        response_cache.clear()
        transport.close()

    def test_exact_cache_and_expiry(self):
        a = [{"role":"user","content":"hello"}]
        identity = chat.cache_identity("model","key",a)
        response_cache.remember(identity,"answer")
        self.assertEqual(chat.cached("model","key",a),"answer")
        self.assertIsNone(chat.cached("model","other-key",a))
        self.assertIsNone(chat.cached("another","key",a))
        self.assertIsNone(chat.cached("model","key",a+[{"role":"user","content":"next"}]))
        with patch.object(response_cache.time,"monotonic",return_value=10**12):
            self.assertIsNone(chat.cached("model","key",a))

    def test_bounded_context_and_index(self):
        old_data,old_db=server.DATA,server.DB
        try:
            with tempfile.TemporaryDirectory() as path:
                server.DATA=Path(path)
                server.DB=server.DATA/"test.sqlite3"
                server.init_db()
                with closing(server.connect()) as db,db:
                    for i in range(80):
                        db.execute("INSERT INTO messages(role,content,created_at) VALUES (?,?,?)",("user" if i%2==0 else "assistant",str(i)+" example "*1000,"now"))
                    indexes=[r[1] for r in db.execute("PRAGMA index_list(messages)")]
                    self.assertIn("idx_messages_status_id",indexes)
                current="example question"
                result=chat.context(server.connect,current)
                self.assertEqual(result[-1]["content"],current)
                self.assertLessEqual(sum(len(x["content"]) for x in result[:-1]),16000)
                self.assertTrue(any("Сокращённый" in x["content"] for x in result[:-1]))
                with closing(server.connect()) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM messages").fetchone()[0],80)
        finally:
            server.DATA,server.DB=old_data,old_db
