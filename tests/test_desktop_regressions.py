"""Run with: python3 -m unittest discover -s tests -v."""
import importlib.util
import inspect
import pathlib
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = pathlib.Path(__file__).resolve().parents[1]


class DesktopRegressionTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("schoolbot_test", ROOT / "public/schoolbot-mail.py")
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        self.app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.app)

    def test_embedded_javascript_parses_after_python_string_decoding(self):
        script = self.app.PAGE.split("<script>", 1)[1].split("</script>", 1)[0]
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "desktop.js"
            path.write_text(script, encoding="utf-8")
            result = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_saved_account_survives_reload(self):
        with tempfile.TemporaryDirectory() as folder:
            self.app.CONF_PATH = str(pathlib.Path(folder) / ".mailpilot/config.json")
            self.app.CFG = {}
            saved = {"email": "test@example.invalid", "imap_host": "imap.example.invalid",
                     "pass": "fake-test-password", "days": "2", "ollama_model": "auto"}
            self.app.save_cfg(saved)
            self.app.CFG = {}
            self.app.load_cfg()
            self.assertEqual(self.app.CFG, saved)

    def support_storage(self, folder):
        self.app.SUPPORT_PATH = str(pathlib.Path(folder) / "support.json")

    def test_support_on_first_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            self.support_storage(folder)
            self.app.register_support_launch()
            self.assertTrue(self.app.SUPPORT["show"])

    def test_support_every_ten_further_launches(self):
        with tempfile.TemporaryDirectory() as folder:
            self.support_storage(folder)
            self.app.register_support_launch()
            for cycle in range(2):
                for opening in range(9):
                    self.app.register_support_launch()
                    self.assertFalse(self.app.SUPPORT["show"], (cycle, opening))
                self.app.register_support_launch()
                self.assertTrue(self.app.SUPPORT["show"])

    def test_installed_update_shows_support_and_restarts_interval(self):
        with tempfile.TemporaryDirectory() as folder:
            self.support_storage(folder)
            self.app.register_support_launch()
            self.app.register_support_launch()
            self.assertFalse(self.app.SUPPORT["show"])
            self.app.VERSION = "test-next-version"
            self.app.register_support_launch()
            self.assertTrue(self.app.SUPPORT["show"])
            self.app.register_support_launch()
            self.assertFalse(self.app.SUPPORT["show"])

    def test_support_does_not_change_mail_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            self.support_storage(folder)
            self.app.CFG = {"signature": "Test", "days": "2"}
            self.app.register_support_launch()
            self.assertEqual(self.app.CFG, {"signature": "Test", "days": "2"})

    def test_support_storage_failure_does_not_block_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            self.support_storage(folder)
            with patch.object(self.app, "save_support", side_effect=OSError("read only")):
                self.app.register_support_launch()
            self.assertTrue(self.app.SUPPORT["show"])

    def test_schoolbot_button_opens_the_fixed_site_in_the_browser(self):
        self.assertEqual(self.app.SCHOOLBOT_URL, "https://schoolbot.be")
        script = self.app.PAGE.split("<script>", 1)[1].split("</script>", 1)[0]
        self.assertIn('onclick="schoolbot()"', self.app.PAGE)
        self.assertIn("fetch('/api/schoolbot'", script)
        handler = inspect.getsource(self.app.H.do_POST)
        self.assertRegex(handler, r'"/api/schoolbot"[\s\S]{0,160}webbrowser\.open\(SCHOOLBOT_URL\)')

    def test_microsoft_login_requests_mail_permissions(self):
        scopes = self.app.MS_SCOPE.split()
        for needed in ("offline_access", "Mail.ReadWrite", "Mail.Send"):
            self.assertIn(needed, scopes)
        self.assertNotIn("https://graph.microsoft.com/.default", scopes)

    def test_old_microsoft_session_is_refreshed_with_mail_permissions(self):
        with tempfile.TemporaryDirectory() as folder:
            self.app.CONF_PATH = str(pathlib.Path(folder) / "config.json")
            self.app.CFG = {"ms_access": "old", "ms_refresh": "rt", "ms_expiry": 9e12}
            with patch.object(self.app, "_post", return_value={"access_token": "new", "expires_in": 3600}) as post:
                self.assertEqual(self.app.ms_token(), "new")
            self.assertEqual(post.call_args[0][1]["scope"], self.app.MS_SCOPE)

    def test_imap_reply_is_copied_to_sent_and_original_is_marked_answered(self):
        with tempfile.TemporaryDirectory() as folder:
            self.app.HISTORY_PATH = str(pathlib.Path(folder) / "history.json")
            self.app.CFG = {"email": "secretariat@example.invalid", "user": "secretariat@example.invalid",
                            "pass": "fake-test-password"}
            smtp, imap = MagicMock(), MagicMock()
            imap.list.return_value = ("OK", [b'(\\HasNoChildren \\Sent) "/" "Sent Items"'])
            imap.append.return_value = ("OK", [b"saved"])
            imap.store.return_value = ("OK", [b"17 (FLAGS (\\Answered))"])
            reply = {"id": "17", "to": "parent@example.invalid", "subject": "Absence",
                     "body": "Bonjour, voici la réponse.", "message_id": "<original@example.invalid>"}
            with patch.object(self.app, "smtp_connect", return_value=smtp), \
                    patch.object(self.app, "imap_connect", return_value=imap):
                result = self.app.send(reply)
            self.assertTrue(result["ok"])
            self.assertEqual(result["warning"], "")
            smtp.send_message.assert_called_once()
            appended = imap.append.call_args.args
            self.assertEqual(appended[0], "Sent Items")
            self.assertEqual(appended[1], "\\Seen")
            self.assertIn(b"Bonjour, voici la", appended[3])
            self.assertEqual(imap.store.call_args.args, ("17", "+FLAGS", "(\\Answered)"))
            self.assertEqual(self.app.load_history()[0]["body"], reply["body"])

    def test_microsoft_reply_marks_original_without_moving_it(self):
        with tempfile.TemporaryDirectory() as folder:
            self.app.HISTORY_PATH = str(pathlib.Path(folder) / "history.json")
            self.app.CFG = {"email": "direction@example.invalid", "ms_email": "direction@example.invalid",
                            "ms_access": "token", "ms_expiry": 9e12}
            self.app.MAILS = {"1": {"gid": "graph-message"}}
            calls = []

            def graph(path, method="GET", body=None):
                calls.append((path, method, body))
                return {"categories": ["École"]} if method == "GET" else {}

            reply = {"id": "1", "to": "parent@example.invalid", "subject": "Inscription", "body": "Réponse envoyée."}
            with patch.object(self.app, "graph_reply") as graph_reply, \
                    patch.object(self.app, "graph", side_effect=graph):
                result = self.app.send(reply)
            graph_reply.assert_called_once_with(self.app.MAILS["1"], "Réponse envoyée.")
            updates = [c for c in calls if c[1] == "PATCH"]
            self.assertEqual(len(updates), 1)
            self.assertEqual(updates[0][0], "/me/messages/graph-message")
            self.assertEqual(updates[0][2]["categories"], ["École", self.app.PROCESSED_CATEGORY])
            self.assertTrue(updates[0][2]["isRead"])
            self.assertTrue(result["ok"])
            self.assertEqual(self.app.load_history()[0]["subject"], "Inscription")

    def test_reply_history_survives_restart_and_keeps_the_reply_text(self):
        with tempfile.TemporaryDirectory() as folder:
            self.app.HISTORY_PATH = str(pathlib.Path(folder) / "history.json")
            self.app.CFG = {"email": "secretariat@example.invalid"}
            reply = {"to": "parent@example.invalid", "subject": "Réunion", "body": "La réunion est confirmée."}
            self.app.record_reply(reply, "IMAP/SMTP")
            self.app.MAILS.clear()
            self.app.CFG = {}
            restored = self.app.load_history()
            self.assertEqual(len(restored), 1)
            self.assertEqual(restored[0]["subject"], "Réunion")
            self.assertEqual(restored[0]["body"], "La réunion est confirmée.")
            self.assertEqual(restored[0]["account"], "secretariat@example.invalid")


if __name__ == "__main__":
    unittest.main()