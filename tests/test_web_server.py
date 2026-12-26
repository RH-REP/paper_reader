"""サーバーの土台（web_server.py）とのつなぎ目。部品そのものの動きは、部品の側の試験で見る。

  .venv/bin/python -m unittest tests.test_web_server -v
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import applog  # noqa: E402
import server  # noqa: E402

VOICES = [{"name": "Fake A", "lang": "en_US"}, {"name": "Fake B", "lang": "en_GB"}]


class WebServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        cfg = self.tmp / "config.json"
        cfg.write_text(json.dumps({"data_root": "data", "online_dict": False, "voice": "Fake A"}))
        self.app = server.App(cfg)
        self.srv = server.SITE.server(0, self.app)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ask(self, path, body=None, headers=None):
        h = {"Content-Type": "application/json", "Origin": self.base, **(headers or {})} if body is not None else (headers or {})
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, body, h)) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_config(self):
        with mock.patch.object(server.audio, "voices", lambda: VOICES):
            st, b = self.ask("/api/config")
            got = json.loads(b)
            self.assertEqual((st, got["voice"], got["voices"], got["rate"]), (200, "Fake A", VOICES, 175))
            st, b = self.ask("/api/config", json.dumps({"voice": "Fake B", "rate": 200}).encode())
            self.assertEqual((st, json.loads(b)), (200, {"voice": "Fake B", "rate": 200}))
            st, b = self.ask("/api/config", json.dumps({"voice": "none", "rate": 9999}).encode())     # 無い声・外れた速さは変えない
            self.assertEqual((st, json.loads(b)), (200, {"voice": "Fake B", "rate": 200}))
        self.assertEqual(json.loads((self.tmp / "config.json").read_text())["rate"], 200)

    def test_meta_and_health(self):
        self.assertEqual(json.loads(self.ask("/api/meta")[1])["app"], "paper_reader")
        self.assertIn("data_root", json.loads(self.ask("/api/health")[1]))      # start.command・start_win.py が見る字

    def test_large_pdf_is_not_refused(self):
        """共通の上限（1 MB）より大きい PDF も受ける。中身が PDF でないので、読み終えてから 400"""
        st, b = self.ask("/api/import", b"x" * (3 * 1024 * 1024), {"Content-Type": "application/pdf"})
        self.assertEqual((st, json.loads(b)), (400, {"error": "PDF ではない"}))
        self.assertEqual(json.loads(self.ask("/api/import")[1]), {"active": False})

    def test_empty_feedback_is_not_sent(self):
        with mock.patch.object(server.feedback, "send", side_effect=AssertionError("送ってはいけない")):
            self.assertEqual(self.ask("/api/feedback", b"")[0], 400)

    def test_crash_goes_to_the_log(self):
        """思わぬ誤りは、中身を除いて log/ に残る"""
        with mock.patch.object(applog, "_current", self.app.log), \
                mock.patch.object(self.app.vocab, "list", side_effect=RuntimeError("secret words")):
            self.app.log.echo = False
            self.assertEqual(self.ask("/api/vocab")[0], 500)
        text = self.app.log.tail(200) + "".join(p.read_text() for p in (self.tmp / "log" / "crash").glob("*/report.md"))
        self.assertIn("RuntimeError", text)
        self.assertNotIn("secret words", text)


if __name__ == "__main__":
    unittest.main()
