import unittest
from backend import chat, cloud_settings

class ChatTest(unittest.TestCase):
    def test_normalize(self):
        value=chat.normalize({"content":"test","attachments":[{"name":"a.txt","text":"hello"}]})
        self.assertIn("hello",value)
        with self.assertRaises(cloud_settings.SettingsError):
            chat.normalize({"content":"test","attachments":[{"name":"a.exe","text":"hello"}]})
    def test_skills(self):
        self.assertIn("2",chat.local_skill("/count one two"))
        self.assertIn("/time",chat.local_skill("/help"))
        self.assertIsNone(chat.local_skill("hello"))
