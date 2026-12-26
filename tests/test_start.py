"""起動口（start.command・start_win.py）の試験。もう動いている物の扱いを server.py に任せていることを、
初めての起動・同じ版・違う置き場・新しい版の 4 とおりで見る。

写しを一時のフォルダに作って動かす。ブラウザは開かない（open と BROWSER は、頼まれた住所を書くだけの偽物）。
本物の口（8796 から）は使わない。.venv は、この試験の Python を呼ぶだけの偽物。

  .venv/bin/python -m unittest tests.test_start -v
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKIP = shutil.ignore_patterns(".git", ".venv", "data", "log", "backup", "config.json", "__pycache__", ".pytest_cache", "tests", "pwa", "samples", ".bin")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def meta(url):
    c = http.client.HTTPConnection(url.split("/")[2], timeout=5)
    try:
        c.request("GET", "/api/meta")
        return json.loads(c.getresponse().read())
    except OSError:
        return None
    finally:
        c.close()


class Launcher:
    """2 つの起動口に同じ 4 とおりを当てる"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.app, self.asked = self.tmp / "paper_reader", self.tmp / "asked.txt"
        shutil.copytree(REPO, self.app, ignore=SKIP)
        self.version("1111111")
        self.script(self.app / ".venv" / "bin" / "python", f'exec "{sys.executable}" -B "$@"\n')
        self.script(self.tmp / "fake_browser", f'echo "$1" >>"{self.asked}"\n')
        (self.tmp / ".zshenv").write_text(f'open() {{ "{self.tmp}/fake_browser" "$1" }}\n', encoding="utf-8")
        self.env = dict(os.environ, PAPER_READER_PORT=str(free_port()), APP_START_UPDATED="1", ZDOTDIR=str(self.tmp),
                        BROWSER=f"{self.tmp}/fake_browser %s")
        self.pids = set()
        self.addCleanup(self.stop_all)

    @staticmethod
    def script(path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)

    def version(self, sha):
        (self.app / ".git").mkdir(exist_ok=True)
        (self.app / ".git" / "HEAD").write_text(sha + "\n", encoding="utf-8")

    def records(self, name):
        (self.app / "config.json").write_text(json.dumps({"data_root": name, "online_dict": False}), encoding="utf-8")

    def stop_all(self):
        for pid in self.pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

    def start(self):
        """起動口を動かし、偽物の open が頼まれるまで待つ。（住所, /api/meta の中身）"""
        before = self.opened()
        self.launch()
        end = time.monotonic() + 60
        while len(self.opened()) == len(before) and time.monotonic() < end:
            time.sleep(0.1)
        new = self.opened()[len(before):]
        self.assertEqual(len(new), 1, "ブラウザで開くのは 1 回だけ")
        for _ in range(50):
            got = meta(new[0])
            if got:
                break
            time.sleep(0.1)
        self.assertEqual(got["app"], "paper_reader")
        self.pids.add(got["pid"])
        return new[0], got

    def opened(self):
        return self.asked.read_text(encoding="utf-8").split() if self.asked.exists() else []

    def test_four_ways(self):
        url, first = self.start()                                    # 初めての起動
        self.assertEqual(first["version"], "1111111")
        self.assertTrue((self.app / "config.json").is_file(), "設定の雛形から config.json を作る")
        self.assertTrue((self.app / "data").is_dir())

        self.assertEqual(self.start(), (url, first))                 # 同じ版：動いている方を開く

        self.records("other")                                        # 違う置き場：開かない・止めない
        url2, other = self.start()
        self.assertNotEqual(url2, url)
        self.assertEqual(meta(url), first)

        self.records("data")                                         # 新しい版：同じ置き場の前の版とだけ入れ替わる
        self.version("2222222")
        url3, newer = self.start()
        self.assertEqual((url3, newer["version"]), (url, "2222222"))
        self.assertNotEqual(newer["pid"], first["pid"])
        self.assertEqual(meta(url2), other)


@unittest.skipUnless(sys.platform == "darwin", "start.command は Mac 用")
class StartCommandTest(Launcher, unittest.TestCase):
    def launch(self):
        r = subprocess.run([str(self.app / "start.command")], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_failure_is_reported(self):
        (self.app / "server.py").write_text('raise SystemExit("こわれた")\n', encoding="utf-8")
        r = subprocess.run([str(self.app / "start.command")], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("起動できませんでした", r.stdout)
        self.assertIn("こわれた", r.stdout)
        self.assertEqual(self.opened(), [])


@unittest.skipIf(os.name == "nt", ".venv と BROWSER の偽物が sh で書いてある")
class StartWinTest(Launcher, unittest.TestCase):
    def launch(self):
        p = subprocess.Popen([sys.executable, "-B", str(self.app / "start_win.py")], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def stop():
            self.stop_all()                                          # 中のサーバーが終われば、起動口も終わる
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(5)
        self.addCleanup(stop)


if __name__ == "__main__":
    unittest.main()
