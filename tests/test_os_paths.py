"""Mac 以外（Windows など）の道筋のテスト。OS を差し替えて、代わりの道筋が選ばれることと、
道具が無いときに落ちずに日本語の案内が出ることを確かめる。

- 和訳: Mac 以外は Apple の翻訳が無い → state = unsupported（reason = os）。PAPER_READER_TRANSLATOR の口は残る
- 読み上げ: Windows は PowerShell の System.Speech（SAPI）→ ffmpeg で m4a。PowerShell は偽物に差し替え
  （WAV だけ作る）、ffmpeg・ffprobe は本物を使う（無ければその試験は飛ばす）
- 音声フォルダを開く: Windows は os.startfile

Windows の実機では確かめていない。

  .venv/bin/python -m unittest tests.test_os_paths -v
"""
import base64
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "tools"))
sys.path.insert(0, str(HERE / "tests"))
import audio  # noqa: E402
import extract  # noqa: E402
import make_sample_pdf  # noqa: E402
import translate  # noqa: E402
from test_translate import FAKE  # noqa: E402

REAL_RUN = subprocess.run


def as_os(module, name):
    return mock.patch.object(module, "current_platform", lambda: name)


class TranslateOsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.paper = extract.extract_file(make_sample_pdf.make(cls.tmp / "s.pdf"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.saved = os.environ.pop("PAPER_READER_TRANSLATOR", None)

    def tearDown(self):
        os.environ.pop("PAPER_READER_TRANSLATOR", None)
        if self.saved is not None:
            os.environ["PAPER_READER_TRANSLATOR"] = self.saved

    def test_windows_without_translator_is_unsupported(self):
        d = self.tmp / "win"
        d.mkdir()
        with as_os(translate, "win32"):
            with self.assertRaises(translate.TranslatorUnavailable):
                translate.translator()
            st = translate.generate(d, self.paper)
        self.assertEqual((st["state"], st.get("reason")), ("unsupported", "os"))
        self.assertIn("この OS では和訳が使えません", st["error"])
        self.assertEqual(translate.status(d)["state"], "unsupported")

    def test_windows_keeps_the_replaceable_translator(self):
        p = self.tmp / "fake_ok"
        p.write_text(FAKE % (sys.executable, "ok"))
        p.chmod(0o755)
        os.environ["PAPER_READER_TRANSLATOR"] = str(p)
        d = self.tmp / "win_fake"
        d.mkdir()
        with as_os(translate, "win32"):
            st = translate.generate(d, self.paper)
        self.assertEqual(st["state"], "done")

    def test_mac_still_builds_with_swiftc(self):
        """Mac では従来どおり swiftc で作る道筋（swiftc が無いときの文言も今のまま）。"""
        with as_os(translate, "darwin"), mock.patch.object(translate, "BINARY", self.tmp / "nope" / "mt"), \
                mock.patch.object(translate.shutil, "which", lambda name: None):
            with self.assertRaises(RuntimeError) as cm:
                translate.translator()
        self.assertNotIsInstance(cm.exception, translate.TranslatorUnavailable)
        self.assertIn("swiftc が無い", str(cm.exception))


def fake_powershell(calls):
    """powershell の呼び出しを横取りする。声の一覧は決まった答え、読み上げは無音の WAV を作る。"""
    def run(cmd, *a, **kw):
        if not (cmd and cmd[0] == "powershell"):
            return REAL_RUN(cmd, *a, **kw)
        script = base64.b64decode(cmd[cmd.index("-EncodedCommand") + 1]).decode("utf-16-le")
        env = kw.get("env") or {}
        calls.append((script, {k: v for k, v in env.items() if k.startswith("PR_TTS_")}))
        if "GetInstalledVoices" in script:
            out = "Microsoft Zira Desktop\ten-US\nMicrosoft Haruka Desktop\tja-JP\n"
            return subprocess.CompletedProcess(cmd, 0, out, "")
        text = Path(env["PR_TTS_TEXT"]).read_text(encoding="utf-8")
        hz = int(env["PR_TTS_HZ"])
        with wave.open(env["PR_TTS_WAV"], "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(hz)
            w.writeframes(b"\x00\x00" * int(hz * (0.3 + 0.01 * len(text))))
        return subprocess.CompletedProcess(cmd, 0, "", "")
    return run


class AudioOsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def small_paper(self):
        paper = extract.extract_file(make_sample_pdf.make(self.tmp / "s.pdf"))
        paper["sections"] = paper["sections"][:2]
        return paper

    def test_engine_by_os(self):
        self.assertEqual(audio.tts_engine("darwin"), "say")
        self.assertEqual(audio.tts_engine("win32"), "sapi")
        self.assertIsNone(audio.tts_engine("linux"))

    def test_sapi_rate(self):
        self.assertEqual(audio.sapi_rate(175), 0)
        self.assertEqual(audio.sapi_rate(525), 10)       # 3倍で上限
        self.assertEqual(audio.sapi_rate(1000), 10)
        self.assertEqual(audio.sapi_rate(30), -10)
        self.assertGreater(audio.sapi_rate(260), 0)
        self.assertLess(audio.sapi_rate(90), 0)

    def test_windows_voices_are_english_only(self):
        calls = []
        with as_os(audio, "win32"), mock.patch.object(audio, "_powershell", lambda: "powershell"), \
                mock.patch.object(audio.subprocess, "run", fake_powershell(calls)):
            vs = audio.voices()
            self.assertEqual(audio.resolve_voice(None), "Microsoft Zira Desktop")   # Ava が無ければ最初の英語の声
        self.assertEqual(vs, [{"name": "Microsoft Zira Desktop", "lang": "en_US"}])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg / ffprobe が無い")
    def test_windows_generate_with_sapi_and_ffmpeg(self):
        paper = self.small_paper()
        d = self.tmp / "paper"
        d.mkdir()
        calls = []
        with as_os(audio, "win32"), mock.patch.object(audio, "_powershell", lambda: "powershell"), \
                mock.patch.object(audio.subprocess, "run", fake_powershell(calls)):
            st = audio.generate(d, paper, rate=260, workers=2)
            self.assertEqual(st["state"], "done", st.get("error"))
            for it in audio.items(paper):
                self.assertTrue((d / "audio" / f"{it['id']}.m4a").stat().st_size > 500, it["id"])
            self.assertTrue((d / "export" / "00_all.m4a").exists())
            # 長さの書き足し（古い音声用）は ffprobe で測る
            s = audio.status(d)
            del s["durations"]
            audio._write_status(d, s)
            durs = audio.ensure_durations(d, paper)["durations"]
            self.assertTrue(durs and all(v > 0.2 for v in durs.values()), durs)
        says = [env for script, env in calls if "SetOutputToWaveFile" in script]
        self.assertTrue(says)
        self.assertEqual({e["PR_TTS_RATE"] for e in says}, {str(audio.sapi_rate(260))})
        self.assertEqual({e["PR_TTS_HZ"] for e in says}, {str(audio.RATE_HZ)})
        self.assertEqual({e["PR_TTS_VOICE"] for e in says}, {"Microsoft Zira Desktop"})
        info = REAL_RUN(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0",
                         str(d / "export" / "00_all.m4a")], capture_output=True, text=True).stdout
        self.assertIn("aac", info)
        self.assertFalse(list(d.rglob("*.txt")))        # 文を渡すための一時ファイルは残らない

    def test_windows_without_powershell_reports_in_japanese(self):
        d = self.tmp / "p"
        d.mkdir()
        with as_os(audio, "win32"), mock.patch.object(audio, "_powershell", lambda: None):
            self.assertEqual(audio.voices(), [])
            st = audio.generate(d, self.small_paper())
        self.assertEqual(st["state"], "error")
        self.assertIn("PowerShell", st["error"])

    def test_windows_without_ffmpeg_reports_in_japanese(self):
        d = self.tmp / "p"
        d.mkdir()
        calls = []
        with as_os(audio, "win32"), mock.patch.object(audio, "_powershell", lambda: "powershell"), \
                mock.patch.object(audio, "_ffmpeg", lambda name="ffmpeg": None), \
                mock.patch.object(audio.subprocess, "run", fake_powershell(calls)):
            st = audio.generate(d, self.small_paper())
            self.assertEqual(audio._m4a_seconds(d / "none.m4a"), 0.0)
        self.assertEqual(st["state"], "error")
        self.assertIn("ffmpeg が見つかりません", st["error"])

    def test_other_os_reports_in_japanese(self):
        d = self.tmp / "p"
        d.mkdir()
        with as_os(audio, "linux"):
            self.assertEqual(audio.voices(), [])
            st = audio.generate(d, self.small_paper())
        self.assertEqual(st["state"], "error")
        self.assertIn("この OS では読み上げの音声を作れません", st["error"])


class RevealTest(unittest.TestCase):
    def test_windows_opens_explorer(self):
        import server
        opened = []
        with mock.patch.object(server.sys, "platform", "win32"), \
                mock.patch("os.startfile", opened.append, create=True):
            server.reveal_folder(Path("export"))
        self.assertEqual(opened, ["export"])

    def test_mac_uses_open(self):
        import server
        cmds = []
        with mock.patch.object(server.sys, "platform", "darwin"), \
                mock.patch.object(server.subprocess, "run", lambda cmd, **kw: cmds.append(cmd)):
            server.reveal_folder(Path("export"))
        self.assertEqual(cmds, [["open", "export"]])


if __name__ == "__main__":
    unittest.main()
