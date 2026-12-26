# 記録の置き場の違う起動を取り違えないことの試験。本物の起動の口（main）を別の process で動かし、終わったら必ず止める。
# ブラウザは開かない。設定・記録・log は一時のフォルダに置く。
import http.client
import json
import re
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TwoRecordsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.port = free_port()

    def start(self, records):
        """起動して、最初の 1 行（開いた場所の知らせ）まで待つ。(process, 口, その行)"""
        p = subprocess.Popen([sys.executable, "-B", str(REPO / "server.py")] + self.args(records)
                             + ["--port", str(self.port), "--no-open", "--idle-minutes", "0"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")

        def stop():
            if p.poll() is None:
                p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(5)
            p.stdout.close()
        self.addCleanup(stop)
        late = threading.Timer(20, p.kill)                # 起きなければ、待ち続けずに落とす
        late.start()
        try:
            line = next((x for x in p.stdout if "http://" in x), "")
        finally:
            late.cancel()
        found = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
        self.assertTrue(found, "起動しなかった")
        return p, int(found.group(1)), line

    def pid(self, port):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            c.request("GET", "/api/meta")
            return json.loads(c.getresponse().read())["pid"]
        finally:
            c.close()

    def args(self, records):
        """設定ファイルは同じ場所のまま、中の data_root だけを替える"""
        cfg = self.tmp / "config.json"
        cfg.write_text(json.dumps({"data_root": records, "online_dict": False}), encoding="utf-8")
        return ["--config", str(cfg)]

    def test_other_records_are_another_app(self):
        first, port, _ = self.start("a")
        other, port2, _ = self.start("b")
        self.assertNotEqual(port, port2)
        self.assertIsNone(first.poll(), "違う記録の起動が、先の物を終わらせた")
        self.assertEqual((self.pid(port), self.pid(port2)), (first.pid, other.pid))

    def test_same_records_open_the_running_one(self):
        first, port, _ = self.start("a")
        again, port2, line = self.start("a")
        self.assertEqual(again.wait(10), 0)
        self.assertEqual(port2, port)
        self.assertIn("もう動いています", line)
        self.assertIsNone(first.poll())
        self.assertEqual(self.pid(port), first.pid)


if __name__ == "__main__":
    unittest.main()
