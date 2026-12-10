"""macOS の say で読み上げ音声を作り、m4a（AAC）で保存する。iPhone・Android・どのブラウザでも鳴る。

  data/papers/<id>/audio/<sid>_h.m4a      章見出し（"Section 2. Design Drivers."）
  data/papers/<id>/audio/<sid>_<k>.m4a    章の k 文目（1始まり。引用を除いた読み上げ用の文）
  data/papers/<id>/audio/cache/<鍵>.wav/.m4a  文ごとの音声の控え。鍵 = 声・速さ・読む文の目印。章を編集して文の番号が
                                          ずれても、同じ文は作り直さずここから写す（今の文に使わない控えは作り終えたら消す）
  data/papers/<id>/audio/audio.json       作成の状態（state, voice, rate, total, done, durations = {音声id: 秒}, ...）
  data/papers/<id>/export/NN_<章>.m4a      スマホに持ち出す用。章（節を含む）を1本にしたもの。後付けは作らない
  data/papers/<id>/export/00_all.m4a      本文全体を1本にしたもの

作り方: say → WAV（16bit 22.05kHz mono）→ afconvert で m4a。章の1本ものは WAV を無音をはさんでつないでから変換する。

Mac 以外（tts_engine()）:
  Windows … PowerShell の System.Speech（SAPI）で同じ形の WAV を作り、ffmpeg で m4a にする。長さは ffprobe で測る。
            **Windows の実機では未確認**（この Mac で、PowerShell を呼ぶ所を偽物に差し替えて試しただけ）。
  そのほか … 読み上げの仕組みが無いので、音声づくりは error になり、入れるものを日本語で出す
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pronounce

PRONOUNCER = pronounce.Pronouncer(None)   # 読み方の直し。サーバーは自分の辞書（pronunciations.json）付きのものに差し替える
RATE_HZ = 22050
DATA_FORMAT = f"LEI16@{RATE_HZ}"
GAP_AFTER_HEADING = 0.7
GAP_AFTER_SENTENCE = 0.35
GAP_BETWEEN_SECTIONS = 1.0
DEFAULT_VOICE = "Ava (Premium)"   # 滑らかな声（システム設定で追加する Premium 版）。入っていなければ FALLBACK_VOICES の順に使う
FALLBACK_VOICES = ("Daniel", "Samantha")   # どの Mac にもある声。Daniel はイギリス英語で流暢に聞こえる
BITRATE = 64000                   # 22.05kHz モノラルの AAC で上げられる上限


NOVELTY = {"Albert", "Bad News", "Bahh", "Bells", "Boing", "Bubbles", "Cellos", "Good News", "Jester", "Organ",
           "Superstar", "Trinoids", "Whisper", "Wobble", "Zarvox"}   # 効果音のような声は論文向きでないので出さない


# ---- OS ごとの読み上げの仕組み ----------------------------------------------
# Mac は say と afconvert（従来どおり）。Windows は SAPI（PowerShell の System.Speech）と ffmpeg。

def current_platform() -> str:
    """今の OS（sys.platform）。テストではこれを差し替えて OS を変える。"""
    return sys.platform


def tts_engine(platform: str | None = None) -> str | None:
    """読み上げの仕組み。Mac は "say"、Windows は "sapi"、それ以外は None（使えない）。"""
    platform = current_platform() if platform is None else platform
    if platform == "darwin":
        return "say"
    if platform == "win32":
        return "sapi"
    return None


NO_TTS_HINT = "この OS では読み上げの音声を作れません（Mac の say か Windows の音声合成だけに対応しています）"
NO_FFMPEG_HINT = ("ffmpeg が見つかりません。Windows では音声を m4a にするのに ffmpeg を使います。"
                  "https://ffmpeg.org/download.html から入れて、ffmpeg.exe のあるフォルダを PATH に足すか、"
                  "環境変数 FFMPEG にその場所を書いてください")
NO_POWERSHELL_HINT = "PowerShell（powershell.exe）が見つかりません。Windows の音声合成は PowerShell から呼びます"


def _ffmpeg(name: str = "ffmpeg") -> str | None:
    env = os.environ.get(name.upper())
    if env and os.path.isfile(env):
        return env
    return shutil.which(name)


def _powershell() -> str | None:
    # System.Speech は Windows PowerShell（5.1）にある。PowerShell 7（pwsh）には無いので powershell を先に探す
    return shutil.which("powershell") or shutil.which("powershell.exe")


def sapi_rate(wpm: int) -> int:
    """say の速さ（語/分）を SAPI の Rate（-10〜10。0 が普通、10 で約3倍、-10 で約1/3）に直す。
    175 語/分（say の既定）を 0 とみなす。Windows の実機では聞き比べていない。"""
    r = round(10 * math.log(max(wpm, 1) / 175) / math.log(3))
    return max(-10, min(10, r))


# PowerShell に渡すスクリプトは固定の文字列。文・声・出力先は環境変数で渡す（文をコマンドに埋め込まない）
_PS_VOICES = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
foreach ($v in $s.GetInstalledVoices()) {
  if ($v.Enabled) { [Console]::Out.WriteLine($v.VoiceInfo.Name + "`t" + $v.VoiceInfo.Culture.Name) }
}
"""

_PS_SAY = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($env:PR_TTS_VOICE) { $s.SelectVoice($env:PR_TTS_VOICE) }
$s.Rate = [int]$env:PR_TTS_RATE
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo([int]$env:PR_TTS_HZ, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$s.SetOutputToWaveFile($env:PR_TTS_WAV, $fmt)
$s.Speak([IO.File]::ReadAllText($env:PR_TTS_TEXT, [Text.Encoding]::UTF8))
$s.Dispose()
"""


def _run_powershell(script: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    ps = _powershell()
    if not ps:
        raise RuntimeError(NO_POWERSHELL_HINT)
    env = {**os.environ, **(env_extra or {})}
    # -EncodedCommand（UTF-16LE の base64）で渡す。-Command だと引数の引用符の扱いでスクリプトが崩れることがある
    import base64
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return subprocess.run([ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, check=True)


def voices() -> list[dict]:
    """say で使える英語の声（Windows は SAPI の英語の声。Mac・Windows 以外は空）。"""
    engine = tts_engine()
    if engine == "sapi":
        try:
            out = _run_powershell(_PS_VOICES).stdout
        except (RuntimeError, OSError, subprocess.CalledProcessError):
            return []
        vs = []
        for line in out.splitlines():
            name, _, culture = line.strip().partition("\t")
            if name and culture.startswith("en-"):
                vs.append({"name": name, "lang": culture.replace("-", "_")})
        return vs
    if engine != "say":
        return []
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    vs = []
    for line in out.splitlines():
        m = re.match(r"^(.+?)\s+([a-z]{2}_[A-Z]{2})\s+#", line)
        if m and m.group(2).startswith("en_") and m.group(1).strip() not in NOVELTY:
            vs.append({"name": m.group(1).strip(), "lang": m.group(2)})
    return vs


def resolve_voice(want: str | None) -> str | None:
    names = [v["name"] for v in voices()]
    for v in (want, DEFAULT_VOICE, *FALLBACK_VOICES):
        if v and v in names:
            return v
    return names[0] if names else None


def items(paper: dict) -> list[dict]:
    """読み上げる単位の一覧（見出し＋文）。画面の再生順と同じ。
    読み方は、その論文だけの読み方（sentences.json の "pronunciations"。AI の手直しで付ける）→ 自分の辞書 → 組み込み の順に直す。"""
    local = pronounce.Pronouncer.from_rules(paper.get("pronunciations") or [])
    say = lambda t: PRONOUNCER.apply(local.apply_rules(t))
    out = []
    for sec in paper["sections"]:
        out.append({"id": f"{sec['id']}_h", "sec": sec["id"], "text": say(sec["speech_title"]), "heading": True})
        for k, s in enumerate(sec["sentences"], 1):
            if s["s"]:
                out.append({"id": f"{sec['id']}_{k}", "sec": sec["id"], "text": say(s["s"]), "heading": False})
    return out


def items_hash(paper: dict) -> str:
    """読み上げる中身の目印。文が変わったら（AI の手直し・取り出し直し）音声を作り直すのに使う。"""
    import hashlib
    return hashlib.sha1(json.dumps([(i["id"], i["text"]) for i in items(paper)], ensure_ascii=False).encode()).hexdigest()


def is_current(paper_dir: Path, paper: dict) -> bool:
    """今ある音声が、今の文と合っているか。目印の無い古い音声は、取り出し方の版が同じなら合っているとみなして目印を書き足す。"""
    st = status(paper_dir)
    h = items_hash(paper)
    if st.get("items_hash"):
        return st["items_hash"] == h
    if st.get("state") == "done" and st.get("extractor_version") == paper.get("extractor_version") and not paper.get("manual"):
        st["items_hash"] = h
        _write_status(paper_dir, st)
        return True
    return False


def _cache_key(voice: str | None, rate: int, text: str) -> str:
    import hashlib
    return hashlib.sha1(f"{voice}|{rate}|{text}".encode("utf-8")).hexdigest()[:20]


def _say(text: str, wav: Path, voice: str | None, rate: int):
    engine = tts_engine()
    if engine == "sapi":
        return _say_sapi(text, wav, voice, rate)
    if engine != "say":
        raise RuntimeError(NO_TTS_HINT)
    cmd = ["say", "-r", str(rate), "-o", str(wav), f"--data-format={DATA_FORMAT}"]
    if voice:
        cmd[1:1] = ["-v", voice]
    subprocess.run(cmd + ["--", text], check=True, capture_output=True)


def _say_sapi(text: str, wav: Path, voice: str | None, rate: int):
    """Windows の SAPI で、say と同じ形の WAV（16bit・RATE_HZ・モノラル）を作る。Windows の実機では未確認。"""
    txt = wav.with_name(wav.name + ".txt")
    txt.write_text(text, encoding="utf-8")
    try:
        _run_powershell(_PS_SAY, {"PR_TTS_TEXT": str(txt), "PR_TTS_WAV": str(wav), "PR_TTS_VOICE": voice or "",
                                  "PR_TTS_RATE": str(sapi_rate(rate)), "PR_TTS_HZ": str(RATE_HZ)})
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"Windows の音声合成に失敗しました: {(e.stderr or '').strip()[:300]}") from e
    finally:
        txt.unlink(missing_ok=True)


def _to_m4a(wav: Path, m4a: Path):
    tmp = m4a.with_suffix(".tmp.m4a")
    if tts_engine() == "say":
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", str(BITRATE), str(wav), str(tmp)],
                       check=True, capture_output=True)
    else:
        ff = _ffmpeg()
        if not ff:
            raise RuntimeError(NO_FFMPEG_HINT)
        subprocess.run([ff, "-nostdin", "-loglevel", "error", "-y", "-i", str(wav), "-c:a", "aac",
                        "-b:a", str(BITRATE), "-f", "mp4", str(tmp)], check=True, capture_output=True)
    tmp.replace(m4a)


def _concat(wavs: list[tuple[Path, float]], out: Path):
    """[(wav, 後ろに入れる無音の秒数)] をつなぐ。"""
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE_HZ)
        for p, gap in wavs:
            with wave.open(str(p), "rb") as r:
                w.writeframes(r.readframes(r.getnframes()))
            w.writeframes(b"\x00\x00" * int(RATE_HZ * gap))


def _wav_seconds(p: Path) -> float:
    with wave.open(str(p), "rb") as r:
        return round(r.getnframes() / r.getframerate(), 3)


def _m4a_seconds(p: Path) -> float:
    if tts_engine() != "say":
        probe = _ffmpeg("ffprobe")
        if not probe:
            return 0.0
        out = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                             capture_output=True, text=True).stdout.strip()
        try:
            return round(float(out), 3)
        except ValueError:
            return 0.0
    out = subprocess.run(["afinfo", str(p)], capture_output=True, text=True).stdout
    m = re.search(r"estimated duration:\s*([\d.]+)", out)
    return round(float(m.group(1)), 3) if m else 0.0


def ensure_durations(paper_dir: Path, paper: dict) -> dict:
    """各文の長さが audio.json に無ければ（この機能より前に作った音声）、m4a を測って書き足す。"""
    st = status(paper_dir)
    if st.get("state") != "done" or st.get("durations"):
        return st
    st["durations"] = {it["id"]: _m4a_seconds(paper_dir / "audio" / f"{it['id']}.m4a")
                       for it in items(paper) if (paper_dir / "audio" / f"{it['id']}.m4a").exists()}
    _write_status(paper_dir, st)
    return st


def _slug(title: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")[:60] or "section"


def chapters(paper: dict) -> list[dict]:
    """章（level 1）ごとに、続く節をまとめる。後付けは除く。"""
    out = []
    for sec in paper["sections"]:
        if sec["kind"] == "back":
            continue
        if sec["level"] == 1 or not out:
            out.append({"title": sec["title"], "secs": [sec["id"]]})
        else:
            out[-1]["secs"].append(sec["id"])
    for i, ch in enumerate(out, 1):
        ch["file"] = f"{i:02d}_{_slug(ch['title'])}.m4a"
    return out


def status(paper_dir: Path) -> dict:
    p = paper_dir / "audio" / "audio.json"
    if not p.exists():
        return {"state": "none"}
    return json.loads(p.read_text(encoding="utf-8"))


def _write_status(paper_dir: Path, st: dict):
    p = paper_dir / "audio" / "audio.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def generate(paper_dir: Path, paper: dict, voice: str | None = None, rate: int = 175, workers: int = 4,
             on_progress=None) -> dict:
    """1文ずつの m4a と、持ち出し用の章ごとの m4a を作り直す。"""
    audio_dir, export_dir = paper_dir / "audio", paper_dir / "export"
    cache = audio_dir / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    # 前の音声は、新しい音声がそろうまで消さない（聞いている途中の画面がファイルを取れず、残りを飛ばして止まっていた）。
    # 新しい1文ずつの音声は _new/、章ごとの1本ものは export_new/ に作り、終わってから入れ替える
    new_dir, new_export = audio_dir / "_new", paper_dir / "export_new"
    for d in (new_dir, new_export, audio_dir / "_wav"):
        shutil.rmtree(d, ignore_errors=True)
    new_dir.mkdir()
    new_export.mkdir()
    work = audio_dir / "_wav"
    work.mkdir()
    voice = resolve_voice(voice)
    its = items(paper)
    st = {"state": "running", "voice": voice, "rate": rate, "total": len(its), "done": 0, "reused": 0,
          "extractor_version": paper.get("extractor_version"), "items_hash": items_hash(paper),
          "started_at": datetime.now().isoformat(timespec="seconds")}
    _write_status(paper_dir, st)
    keys = {it["id"]: _cache_key(voice, rate, it["text"]) for it in its}
    locks = {k: threading.Lock() for k in keys.values()}  # 同じ文（同じ見出しなど）を2つのスレッドで作らない
    try:
        def one(it):
            key = keys[it["id"]]
            wav, m4a = cache / f"{key}.wav", cache / f"{key}.m4a"
            with locks[key]:
                reused = wav.exists() and m4a.exists()
                if not reused:
                    tmp = work / f"{it['id']}.wav"
                    _say(it["text"], tmp, voice, rate)
                    _to_m4a(tmp, m4a)
                    tmp.replace(wav)
            shutil.copyfile(wav, work / f"{it['id']}.wav")
            shutil.copyfile(m4a, new_dir / f"{it['id']}.m4a")
            return reused

        with ThreadPoolExecutor(max_workers=workers) as ex:
            for reused in ex.map(one, its):
                st["done"] += 1
                st["reused"] += int(reused)
                _write_status(paper_dir, st)             # 画面のプログレスバー用に1文ごとに書く
                if on_progress:
                    on_progress(st["done"], st["total"])
        used = set(keys.values())
        for f in cache.iterdir():                        # 今の文に使わない控えは消す
            if f.stem not in used:
                f.unlink(missing_ok=True)
        st["phase"] = "chapters"                         # 1文ずつが終わり、章ごとの1本ものをつなぐ段階
        _write_status(paper_dir, st)

        st["durations"] = {it["id"]: _wav_seconds(work / f"{it['id']}.wav") for it in its}   # プログレスバー用
        by_sec: dict[str, list] = {}
        for it in its:
            gap = GAP_AFTER_HEADING if it["heading"] else GAP_AFTER_SENTENCE
            by_sec.setdefault(it["sec"], []).append((work / f"{it['id']}.wav", gap))
        chs = chapters(paper)
        everything = []
        for ch in chs:
            parts = [x for sid in ch["secs"] for x in by_sec.get(sid, [])]
            if not parts:
                continue
            parts[-1] = (parts[-1][0], GAP_BETWEEN_SECTIONS)
            everything += parts
            tmp = work / "_chapter.wav"
            _concat(parts, tmp)
            _to_m4a(tmp, new_export / ch["file"])
        if everything:
            tmp = work / "_all.wav"
            _concat(everything, tmp)
            _to_m4a(tmp, new_export / "00_all.m4a")
        for f in audio_dir.glob("*.m4a"):                # そろったので入れ替える（数ミリ秒）
            f.unlink()
        for f in new_dir.iterdir():
            f.replace(audio_dir / f.name)
        shutil.rmtree(export_dir, ignore_errors=True)
        new_export.replace(export_dir)
        st.update(state="done", chapters=[{"title": c["title"], "file": c["file"]} for c in chs],
                  finished_at=datetime.now().isoformat(timespec="seconds"))
    except Exception as e:  # say / afconvert の失敗など
        st.update(state="error", error=str(e))
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(new_dir, ignore_errors=True)
        shutil.rmtree(new_export, ignore_errors=True)
        _write_status(paper_dir, st)
    return st


def word_audio(words_dir: Path, word: str, voice: str | None, rate: int) -> Path | None:
    """単語の発音（data/words/<声>/<word>.m4a）。無ければ作る。声を変えたら別に作る。"""
    w = word.lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9\-']{0,40}", w):
        return None
    v = resolve_voice(voice)
    words_dir = words_dir / re.sub(r"[^A-Za-z0-9]+", "_", v or "default")
    words_dir.mkdir(parents=True, exist_ok=True)
    spoken = PRONOUNCER.apply(word)                      # 読み方の辞書で直した読み（直したら別のファイル）
    m4a = words_dir / (f"{w}.m4a" if spoken == word else f"{w}__{_cache_key(v, rate, spoken)[:8]}.m4a")
    if not m4a.exists():
        wav = m4a.with_suffix(".wav")
        _say(spoken, wav, v, rate)
        _to_m4a(wav, m4a)
        wav.unlink(missing_ok=True)
    return m4a
