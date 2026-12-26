#!/usr/bin/env python3
"""paper_reader のローカルサーバー。

画面（assets/）を配り、論文の取り込み・章と文・読み上げ音声・単語検索の API を出す。
データの置き場は config.json の data_root（config.json からの相対か絶対パス。既定 data/）。
127.0.0.1 だけで待つ。HTTP の受け答え・守り・起動と終了は web_server.py（shared_modules の部品の写し）が受け持つ。

  GET  /api/health
  GET  /api/meta                        名前・版・pid（web_server.py が返す）
  GET  /api/config                      声・速さ・使える声・辞書の有無
  POST /api/config                      {"voice": ..., "rate": ...} を config.json に保存
  GET  /api/papers                      取り込んだ論文の一覧（meta.json ＋ しおり position ＋ 印の数 marks）
  GET  /api/papers/<id>                 章と文（sentences.json）＋ audio（音声の作成状態）
  POST /api/papers/<id>/reextract       章と文を作り直し、音声も作り直す
  POST /api/papers/<id>/sections        章の編集 {"op": indent|outdent|split|merge|rename, "sec", "sentence", "title", "take"}
                                        文が変わった分だけ音声・訳を作り直す（同じ文は控えから写す）
  POST /api/papers/<id>/audio           音声を今の声・速さで作り直す
  POST /api/papers/<id>/translate       文ごとの日本語訳を作り直す（macOS 内蔵の翻訳。端末内）
  GET  /api/papers/<id>/ai_prompt       AI に手直しを頼むプロンプト（フォルダの場所 ＋ ai_fix_prompt.md）
  GET  /api/papers/<id>/ai_fix          この Mac の Claude Code に頼んだ手直しの状態（available = claude があるか）
  POST /api/papers/<id>/ai_fix          {"action": "start"|"stop", "task": "fix"|"quiz"} 手直し・理解クイズづくりを頼む／止める（1本ずつ）
  GET  /api/papers/<id>/quiz            章ごとの理解クイズ（quiz.json）
  GET  /api/papers/<id>/figures         図・表・数式の一覧（figures.json）
  GET  /api/papers/<id>/glossary        専門用語の一覧（glossary.json。辞書に無い語・略語と元の語・よく出る句と訳）
  GET  /api/papers/<id>/figures/<file>.png  図・表・数式の画像
  POST /api/papers/<id>/reveal          持ち出し用の音声フォルダ（export/）を Finder で開く
  GET  /api/papers/<id>/audio/<item>.m4a    1文ずつの音声
  GET  /api/papers/<id>/export/<file>.m4a   章ごとの音声
  POST /api/import                      本文 = PDF のバイト列、ヘッダー X-Filename = 元のファイル名（URL エンコード）
  GET  /api/pronounce                   読み方の辞書 {"rules": [{"from", "to", "case"}]}
  POST /api/pronounce                   読み方の辞書を保存（変わった文だけ音声が作り直される）
  POST /api/pronounce/preview           {"text"} 直した読みと試聴の音声（/api/preview/<名前>.m4a）
  GET  /api/folders                     フォルダの並びと、論文ごとの入れ先 {"folders", "papers": {id: 名前}}
  POST /api/folders                     {"op": "add"|"rename"|"delete"|"up"|"down", "name", "to"} フォルダを足す・名前を変える・消す・動かす
  POST /api/papers/<id>/folder          {"folder"} 論文をフォルダに入れる（空なら未分類）
  GET  /api/feedback                    改善のコメントの送り先（feedback_repo）と、画面の !○ に書く版（すぐ返る。/api/config は声の一覧で遅い）
  POST /api/feedback                    {"screen", "comment", "version", "context", "screenshot"(data URL), "client_log", "include_log"}
                                        画面の !○ から。GitHub の Issue にする（feedback.py）。記録の末尾を付け、この Mac の場所は伏せる
  POST /api/position                    しおり {"paper_id", "sentence", "section", "item_id", "offset", "done", "total"}
  POST /api/marks/toggle                {"paper_id", "sentence", "section"} 文の印を付ける／外す
  POST /api/marks/<uid>/note            {"note"} 印のメモ
  GET  /api/marks/export?paper=<id>     印を付けた文の Markdown（paper なしで全部の論文）
  POST /api/import_text                 {"title", "text"} 貼り付けた英文を取り込む
  GET  /api/import                      取り込み中の進み具合（何ページ目か。プログレスバー用）
  GET  /api/lookup?w=<語>                単語を引く（単語帳には入れない。registered = 登録済みか）。辞書に無い語は論文の用語集の訳
  POST /api/vocab/add                   {"w", "paper", "sec", "sentence"} で引き直して単語帳に登録する
  GET  /api/word_audio?w=<語>           単語の発音
  GET  /api/vocab                       単語帳
  POST /api/vocab/<n>/delete            単語帳から消す
  GET  /api/review                      次に復習する語（表・裏・4つのボタンの間隔）と残りの数
  POST /api/review/answer               {"headword", "rating": 1-4}（もう一度／難しい／正解／簡単）
  POST /api/review/undo                 この Mac で最後に答えた1件を取り消す
  GET  /api/bundle?papers=<id,id>       スマホ用の zip を作って渡す（ファイルで写すとき）
  POST /api/progress                    本文 = スマホから書き出した記録（JSON）。単語帳に合わせる
  GET  /api/share                       受け渡しページの状態
  GET  /api/qr?t=<文字列>                QR コード（SVG）
  POST /api/share/start                 {"papers": [id...]} で zip を作り、同じ Wi‑Fi 向けの受け渡しページを開く（10分）
  POST /api/share/stop                  受け渡しページを閉じる
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def reveal_folder(path: Path):
    """フォルダをファイルの窓で開く。Mac は従来どおり open。Windows はエクスプローラー（実機では未確認）。"""
    if sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    elif sys.platform == "win32":
        import os
        os.startfile(str(path))  # type: ignore[attr-defined]  # Windows にだけある
    else:
        import shutil
        if shutil.which("xdg-open"):
            subprocess.run(["xdg-open", str(path)], check=False)


import aifix  # noqa: E402
import feedback  # noqa: E402
from applog import AppLog, code_version, scrub  # noqa: E402
import audio  # noqa: E402
import bundle  # noqa: E402
import figures  # noqa: E402
import folders  # noqa: E402
import glossary  # noqa: E402
import pronounce  # noqa: E402
import quality  # noqa: E402
import translate  # noqa: E402
import web_server as web  # noqa: E402
from lookup import Dictionary  # noqa: E402
from share import ShareServer  # noqa: E402
from state import State  # noqa: E402
from store import Store  # noqa: E402
from vocab import Vocab  # noqa: E402

MAX_UPLOAD = 200 * 1024 * 1024                           # PDF
MAX_TEXT = 20 * 1024 * 1024                              # 貼り付けた文・スマホの記録・写真つきのコメント
DEFAULTS = {"feedback_repo": "RH-REP/paper_reader", "feedback_account": "RH-REP",   # 画面の !○ の送り先と、使う gh のアカウント
            "data_root": "data", "voice": audio.DEFAULT_VOICE, "rate": 175, "online_dict": True,
            "pwa_url": "https://rh-rep.github.io/paper_reader/"}


def load_config(path: Path | None) -> dict:
    cfg = dict(DEFAULTS)
    if path and path.exists():
        cfg.update(json.loads(path.read_text(encoding="utf-8")))
    base = path.parent if path else HERE
    root = Path(cfg["data_root"]).expanduser()
    cfg["data_root"] = root if root.is_absolute() else (base / root).resolve()
    return cfg


class App:
    """サーバー全体で1つ。設定・保存先・音声づくりのジョブを持つ。"""

    def __init__(self, config_path: Path | None):
        self.config_path = config_path
        self.cfg = load_config(config_path)
        self.store = Store(self.cfg["data_root"])
        self.folders = folders.Folders(self.store.root / "folders.json")
        self.dict = Dictionary(self.cfg["data_root"], online=self.cfg["online_dict"])
        self.localdict = Dictionary(self.cfg["data_root"], online=False)    # 用語集づくり用（ネットを使わない）
        self._gloss = {"sig": None, "index": {}}
        self.aifix = aifix.AiFixer()
        # 記録は log/ 1か所（applog.py）。置き場は config.json の隣（利用側の clone の直下）
        self.log = AppLog((config_path.parent if config_path else HERE) / "log")
        self.vocab = Vocab(self.cfg["data_root"])
        self.state = State(self.cfg["data_root"])
        audio.PRONOUNCER = self.pron = pronounce.Pronouncer(self.store.root / "pronunciations.json")
        self.lock = threading.Lock()
        self.jobs: dict[str, threading.Thread] = {}
        self.redo: set[str] = set()
        self.share = ShareServer(self.merge_progress)
        self.importing = {"active": False}              # 取り込み中の進み具合

    def merge_progress(self, data: bytes) -> dict:
        prog = bundle.read_progress(data)
        return {**self.vocab.merge(prog), **{f"state_{k}": v for k, v in self.state.merge(prog).items()}}

    def make_bundle(self, ids) -> Path:
        ids = [i for i in ids if re.fullmatch(r"[0-9a-f]{8}", i or "")]
        for i in ids:
            self.store.paper_dir(i)                       # 無い id は KeyError
        return bundle.make_bundle(self.store, self.vocab, ids, self.store.root / "share", self.state)

    def fix_refs(self, q: dict) -> dict:
        """復習カードの例文の音声を、今の文の並びから引き直す（取り出し方を変えると文の番号がずれるため）。
        例文の日本語訳（ja）も付ける（「空欄を埋める」モードで、訳を見て英文の空欄を埋める）。"""
        for e in ((q.get("card") or {}).get("examples") or []):
            e["audio_ref"] = self.audio_ref(e.get("paper_id"), e.get("sentence"))
            e["ja"] = self.sentence_ja(e.get("paper_id"), e.get("sentence"))
        return q

    def sentence_ja(self, pid, sentence) -> str | None:
        """論文の文の日本語訳（文の中身で引く）。"""
        return bundle.sentence_ja(self.store, pid, sentence)

    def audio_ref(self, pid, sentence) -> str | None:
        """引いた文の音声（<論文id>/<音声id>）。見つからなければ None。"""
        if not (pid and sentence):
            return None
        try:
            paper = self.store.load(pid)
        except KeyError:
            return None
        for sec in paper["sections"]:
            for k, s in enumerate(sec["sentences"], 1):
                if s["t"] == sentence and s["s"]:
                    return f"{pid}/{sec['id']}_{k}"
        return None

    def marks_markdown(self, pid: str | None) -> str:
        """印を付けた文を Markdown に（論文ごと・章ごと。英文・訳・メモ・出典）。pid が None なら全部の論文。"""
        metas = {m["id"]: m for m in self.store.list()}
        by_paper: dict[str, list] = {}
        for m in self.state.marks(pid):
            if m["paper_id"] in metas:
                by_paper.setdefault(m["paper_id"], []).append(m)
        out = [f"# 印を付けた文（paper_reader、{datetime.now().strftime('%Y-%m-%d %H:%M')} 書き出し）", ""]
        for p_id, marks in by_paper.items():
            meta = metas[p_id]
            d = self.store.paper_dir(p_id)
            paper = self.store.load(p_id)
            _, ja = translate.view(d, paper)
            order, where = {}, {}
            for sec in paper["sections"]:                  # 論文の中の順に並べ、今の章の名前を付ける
                for k, s in enumerate(sec["sentences"], 1):
                    order.setdefault(s["t"], len(order))
                    where.setdefault(s["t"], (sec["title"], ja.get(f"{sec['id']}_{k}", "")))
            src = meta.get("source_name", "")
            kind = "貼り付けたテキスト" if meta.get("source") == "text" else f"{meta.get('pages', '?')}ページ"
            out += [f"## {meta.get('title') or p_id}", "",
                    f"出典: {src}（{kind}）", ""]
            last_sec = None
            for m in sorted(marks, key=lambda m: order.get(m["sentence"], 1e9)):
                sec_title, j = where.get(m["sentence"], (m.get("section") or "（今の文には見つからない）", ""))
                if sec_title != last_sec:
                    out += [f"### {sec_title}", ""]
                    last_sec = sec_title
                out.append(f"> {m['sentence']}")
                if j:
                    out += [">", f"> {j}"]
                out.append("")
                if m["note"]:
                    out += [f"メモ: {m['note']}", ""]
        if len(out) == 2:
            out.append("（印を付けた文はありません）")
        return "\n".join(out).rstrip() + "\n"

    def python(self) -> str:
        py = HERE / ".venv" / "bin" / "python"
        return str(py if py.exists() else "python3")

    def ai_prompt(self, pid: str) -> tuple[Path, str]:
        """AI に手直しを頼む依頼文（フォルダの場所 ＋ ai_fix_prompt.md）。"""
        d = self.store.paper_dir(pid)
        py = self.python()
        check = f"{shlex.quote(py)} {shlex.quote(str(HERE / 'tools' / 'check_paper.py'))} {shlex.quote(str(d))}"
        fixed = (HERE / "ai_fix_prompt.md").read_text(encoding="utf-8").replace("{check}", check) \
            .replace("{python}", shlex.quote(py)).replace("{folder}", str(d))
        return d, f"{d}\n\n{fixed}"

    def audio_ready(self, pid: str) -> bool:
        """今の文の音声がそろっているか（そろっていない論文を zip で渡すと、スマホではブラウザの読み上げになる）。"""
        try:
            d = self.store.paper_dir(pid)
            return audio.status(d).get("state") == "done" and audio.is_current(d, self.store.load(pid))
        except (KeyError, ValueError):
            return False

    def ai_available(self) -> bool:
        """この Mac の Claude Code に頼めるか（claude があり、この app の .venv がある）。"""
        return bool(aifix.find_cli()) and (HERE / ".venv" / "bin" / "python").exists()

    def quiz_prompt(self, pid: str) -> tuple[Path, str]:
        """理解クイズだけを作らせる依頼文。決まりは ai_fix_prompt.md の「理解クイズ」の節をそのまま使う（1か所で直せるように）。"""
        d, full = self.ai_prompt(pid)
        m = re.search(r"^## 理解クイズ\n.*?(?=^## )", full, re.S | re.M)
        check = re.search(r"^\s+(\S*python\S*\s+\S*check_paper\.py\s+\S+)\s*$", full, re.M)
        body = (f"{d}\n\n上のフォルダは、英語論文の読み上げ app「paper_reader」が取り込んだ論文1本です。"
                "sentences.json（章と文）を読み、**理解クイズ（quiz.json）だけ**を作ってください。"
                "sentences.json・figures.json などほかのファイルは変えないでください。\n\n"
                + (m.group(0) if m else "") +
                f"\n作ったら、次のコマンドでエラーが無いことを確かめる:\n   {check.group(1) + ' --quiz-only' if check else ''}\n")
        return d, body

    def start_ai_fix(self, pid: str, task: str = "fix") -> dict:
        d, prompt = self.quiz_prompt(pid) if task == "quiz" else self.ai_prompt(pid)

        def done(st):                                # 手直しが終わったら音声・訳・用語集を今の文で作り直す
            try:
                self.store.load(pid)
                self.start_audio(pid)
                self.start_translate(pid)
                self.start_glossary(pid)
            except (ValueError, KeyError) as e:
                st["result"] = f"{st.get('result', '')}\n（app が読めない: {e}）"
        return self.aifix.start(pid, d, prompt, self.python(), done, task)

    @staticmethod
    def quiz_count(d: Path) -> dict:
        try:
            q = json.loads((d / "quiz.json").read_text(encoding="utf-8"))
            return {"chapters": len(q.get("chapters", [])), "questions": sum(len(c.get("questions", [])) for c in q.get("chapters", []))}
        except (OSError, ValueError):
            return {"chapters": 0, "questions": 0}

    def quality(self, pid: str, d: Path, paper: dict) -> dict:
        return quality.summary(quality.inspect(paper, figures.status(d).get("items", []) if (d / "original.pdf").exists() else None))

    def preview(self, text: str) -> dict:
        """読み方の試聴。直した読み（spoken）と、その音声のファイル名。data/preview/ に最近の 40 本だけ残す。"""
        spoken = self.pron.apply(text)
        d = self.store.root / "preview"
        d.mkdir(exist_ok=True)
        voice = audio.resolve_voice(self.cfg["voice"])
        name = audio._cache_key(voice, self.cfg["rate"], spoken) + ".m4a"
        if not (d / name).exists():
            wav = d / (name + ".wav")
            audio._say(spoken, wav, voice, self.cfg["rate"])
            audio._to_m4a(wav, d / name)
            wav.unlink(missing_ok=True)
        for old in sorted(d.glob("*.m4a"), key=lambda p: p.stat().st_mtime)[:-40]:
            old.unlink(missing_ok=True)
        return {"text": text, "spoken": spoken, "url": f"/api/preview/{name}"}

    def save_config(self, voice=None, rate=None):
        if voice is not None:
            self.cfg["voice"] = voice
        if rate is not None:
            self.cfg["rate"] = int(rate)
        if self.config_path:
            raw = json.loads(self.config_path.read_text(encoding="utf-8")) if self.config_path.exists() else {}
            raw.update(voice=self.cfg["voice"], rate=self.cfg["rate"])
            self.config_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _loop(self, key: str, pid: str, run, current):
        """仕事を走らせ、終わったときに文が変わっていれば（作っている最中に章を編集したなど）今の文でもう一度走らせる。"""
        while True:
            try:
                st = run(self.store.paper_dir(pid), self.store.load(pid))
                if isinstance(st, dict) and st.get("state") == "error":
                    self.log(f"仕事の失敗 {key}: {str(st.get('error', ''))[:300]}")
            except Exception:
                self.log.crash(key, traceback.format_exc())
                with self.lock:
                    self.jobs.pop(key, None)
                return
            with self.lock:
                d = self.store.paper_dir(pid)
                if key not in self.redo and current(d, self.store.load(pid)):
                    self.jobs.pop(key, None)
                    return
                self.redo.discard(key)

    def _start(self, key: str, pid: str, force: bool, run, current, done_states) -> bool:
        with self.lock:
            t = self.jobs.get(key)
            if t and t.is_alive():
                if force:
                    self.redo.add(key)                   # 走っている仕事が終わったら、もう一度走らせる
                return False
            d = self.store.paper_dir(pid)
            paper = self.store.load(pid)
            # 作り終えたもの・失敗したものは、文が変わる（手直し・章の編集・取り出し直し）か明示の作り直しまで触らない
            if not force and self._status(key, d).get("state") in done_states and current(d, paper):
                return False
            t = threading.Thread(target=self._loop, args=(key, pid, run, current), daemon=True, name=key)
            self.jobs[key] = t
            t.start()
            return True

    @staticmethod
    def _status(key: str, d: Path) -> dict:
        return translate.status(d) if key.startswith("tr-") else audio.status(d)

    def start_audio(self, pid: str, force=False) -> bool:
        """その論文の音声づくりを裏で始める。すでに走っていれば、終わったあとに今の文と合うか確かめ直す。"""
        return self._start(f"audio-{pid}", pid, force,
                           lambda d, p: audio.generate(d, p, self.cfg["voice"], self.cfg["rate"]),
                           audio.is_current, ("done", "error"))

    def start_translate(self, pid: str, force=False) -> bool:
        """その論文の日本語訳づくりを裏で始める（音声とは別の仕事として並べて走る）。"""
        return self._start(f"tr-{pid}", pid, force, translate.generate,
                           translate.is_current,
                           ("done", "need_install", "unsupported", "error"))

    def start_glossary(self, pid: str, force=False) -> bool:
        """専門用語の一覧づくり（訳の仕組みを使うので、訳のあとに走ることが多い）。"""
        return self._start(f"gl-{pid}", pid, force, lambda d, p: glossary.generate(d, p, self.localdict),
                           glossary.is_current, ("done", "no_translation"))

    @staticmethod
    def _term_key(w: str) -> str:
        w = w.lower()
        return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w   # actuators → actuator、DMs → dm

    def glossary_index(self) -> dict:
        """全部の論文の用語集をまとめた索引 {語の鍵: {論文id: 項目}}。glossary.json が変わったときだけ作り直す。"""
        files = sorted(self.store.papers.glob("*/glossary.json"))
        sig = tuple((str(f), f.stat().st_mtime) for f in files)
        if sig != self._gloss["sig"]:
            idx: dict[str, dict] = {}
            titles = {m["id"]: m.get("title", "") for m in self.store.list()}
            for f in files:
                pid = f.parent.name
                for t in json.loads(f.read_text(encoding="utf-8")).get("terms", []):
                    if not t.get("ja") or t["kind"] == "phrase":
                        continue
                    per = idx.setdefault(self._term_key(t["term"]), {})
                    if pid not in per or per[pid]["count"] < t["count"]:
                        per[pid] = {**t, "paper": titles.get(pid, ""), "paper_id": pid}
            self._gloss = {"sig": sig, "index": idx}
        return self._gloss["index"]

    def lookup(self, word: str, pid: str | None = None) -> dict:
        """辞書で引き、無い語（派生語・部分でしか引けない語も）は論文の用語集の訳を出す。読んでいる論文の用語集を先に使う。"""
        res = self.dict.lookup(word)
        if res["found"] and res.get("note") not in ("近い語", "部分"):
            return res
        per = self.glossary_index().get(self._term_key(res.get("normalized") or word))
        if not per:
            return res
        t = per.get(pid) or max(per.values(), key=lambda x: x["count"])
        mean = t["ja"] + (f"（{t['expansion']}）" if t.get("expansion") else "")
        return {**res, "found": True, "source": f"用語集（端末内の翻訳・{t['paper'][:40]}）", "headword": t["term"],
                "entries": [{"word": t["term"], "mean": mean}] + (res["entries"] if res["found"] else []),
                "note": "専門用語"}

    def resume_pending(self):
        """起動時: 音声・訳がまだ無い・途中で止まった論文の仕事を始める。"""
        for m in self.store.list():
            d = self.store.paper_dir(m["id"])
            if audio.status(d).get("state") in ("none", "running"):
                self.start_audio(m["id"], force=True)
            if translate.status(d).get("state") in ("none", "running"):
                self.start_translate(m["id"], force=True)
            if glossary.status(d).get("state") in ("none", "running"):
                self.start_glossary(m["id"], force=True)

    def send_feedback(self, b: dict) -> dict:
        """画面の !○ から来た改善のコメントを Issue にする。システムの記録の末尾を付け、この Mac の場所は伏せる。"""
        import base64
        shot = None
        m = re.match(r"^data:image/png;base64,(.+)$", str(b.get("screenshot") or ""), re.S)
        if m:
            shot = base64.b64decode(m.group(1))
        root = self.store.root
        log = ""
        if b.get("include_log", True):
            log = "---- server.log（末尾） ----\n" + self.log.tail(80)
            if b.get("client_log"):
                log += "\n---- 画面の記録（再生・エラー） ----\n" + str(b["client_log"])[-6000:]
        ctx = {k: scrub(str(v), root)[:2000] for k, v in (b.get("context") or {}).items() if v}
        report = {"screen": str(b.get("screen") or "?")[:80], "comment": str(b.get("comment") or "")[:8000],
                  "app": "paper_reader", "version": str(b.get("version") or "")[:80], "context": ctx,
                  "screenshot": shot, "log": scrub(log, root)}
        res = feedback.send(self.cfg["feedback_repo"], self.cfg["feedback_account"], report)
        self.log(f"改善のコメントを送った: #{res['number']} [{report['screen']}]")
        return res


# ---- 受け口（HTTP の受け答え・守り・起動と終了は web_server.py。ここは、頼みを受けて返事を返すだけ）----
NONE = "not found"


def paper_dir(q, pid) -> Path:
    try:
        return q.app.store.paper_dir(pid)
    except KeyError:
        raise web.Fail(NONE, 404) from None


def by_paper(table: dict, files: dict | None = None):
    """/api/papers/<id>/<すること> を振り分ける。table: {すること: 関数(q, 論文id, フォルダ)}、files: {フォルダ名: (名前の形, 種類)}"""
    def run(q):
        pid, _, act = q.rest.partition("/")
        folder, _, name = act.partition("/")
        pattern, ctype = (files or {}).get(folder, (None, None)) if name else (None, None)
        if not re.fullmatch(r"[0-9a-f]{8}", pid) or not (act in table or (pattern and re.fullmatch(pattern, name))):
            raise web.Fail(NONE, 404)
        d = paper_dir(q, pid)
        return table[act](q, pid, d) if act in table else send_file(d / folder, name, ctype)
    return run


def send_file(folder: Path, name: str, ctype: str):
    f = web.inside(folder, name)
    if f is None:
        raise web.Fail(NONE, 404)
    return web.File(f, ctype)


def load(app, pid: str) -> dict:
    try:
        return app.store.load(pid)
    except ValueError as e:                              # 手直しした sentences.json が壊れている
        raise web.Fail(str(e), 422) from None


def audio_view(d: Path, paper: dict) -> dict:
    """音声の状態。文が変わって作り直しが始まる直前も「作っている」として返す（古い番号の音声を鳴らさない）。"""
    au = audio.ensure_durations(d, paper)
    if au.get("state") in ("done", "error") and not audio.is_current(d, paper):
        au = {**au, "state": "running", "done": 0, "total": len(audio.items(paper)), "phase": None}
    return au


def paper_payload(app, pid: str, d: Path, paper: dict) -> dict:
    app.start_audio(pid)                                 # 無い・古い（文が変わった）ときだけ始まる
    app.start_translate(pid)
    gl = glossary.status(d)
    # 訳の仕組みが一時的に使えず訳なしで作った用語集は、訳が使えるようになっていれば作り直す
    app.start_glossary(pid, force=gl.get("state") == "no_translation" and translate.status(d).get("state") == "done")
    tr, ja = translate.view(d, paper)
    au = audio_view(d, paper)
    gl = glossary.status(d)
    return {**paper, "quality": app.quality(pid, d, paper),
            "quiz": app.quiz_count(d),
            "ai_fix": get_ai_fix_of(app, d),
            "audio": au, "ja": ja, "translation": tr, "has_pdf": (d / "original.pdf").exists(),
            "glossary": {"state": gl.get("state"), "current": glossary.is_current(d, paper), "terms": gl.get("terms", [])},
            "marks": app.state.marks(pid), "position": app.state.positions().get(pid)}


def get_ai_fix_of(app, d: Path) -> dict:
    return {**aifix.status(d), "available": app.ai_available(), "busy": app.aifix.running()}


def get_config(q):
    app = q.app
    meta = app.dict.path.parent / "meta.json"
    return {"version": code_version(), "feedback_repo": app.cfg["feedback_repo"],
            "voice": audio.resolve_voice(app.cfg["voice"]), "rate": app.cfg["rate"],
            "pwa_url": app.cfg["pwa_url"],
            "voices": audio.voices(), "dict": app.dict.available(),
            "dict_meta": json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else None}


def post_config(q):
    app, voice, rate = q.app, q.json.get("voice"), q.json.get("rate")
    names = {v["name"] for v in audio.voices()}
    app.save_config(voice if voice in names else None,
                    int(rate) if isinstance(rate, (int, float)) and 90 <= rate <= 360 else None)
    return {"voice": app.cfg["voice"], "rate": app.cfg["rate"]}


def get_papers(q):
    app = q.app
    pos = app.state.positions()
    counts: dict[str, int] = {}
    for mk in app.state.marks():
        counts[mk["paper_id"]] = counts.get(mk["paper_id"], 0) + 1
    where = app.folders.get()["papers"]
    return [{**m, "position": pos.get(m["id"]), "marks": counts.get(m["id"], 0),
             "audio_ready": app.audio_ready(m["id"]), "folder": where.get(m["id"], "")} for m in app.store.list()]


def get_figures(q, pid, d):
    if not (d / "original.pdf").exists():                # 貼り付けたテキストには図が無い
        return {"version": 0, "items": []}
    try:
        return figures.extract(d)                        # 無い・古いときだけ作る（前に取り込んだ論文もここで作られる）
    except Exception as e:
        return {"version": 0, "items": [], "error": str(e)}


def get_ai_prompt(q, pid, d):
    folder, prompt = q.app.ai_prompt(pid)
    return {"folder": str(folder), "prompt": prompt}


def get_quiz(q, pid, d):
    qp = d / "quiz.json"
    try:
        return json.loads(qp.read_text(encoding="utf-8")) if qp.exists() else {"chapters": []}
    except ValueError:
        return {"chapters": [], "error": "quiz.json が読めない"}


def get_glossary(q, pid, d):
    gl = glossary.status(d)
    try:
        gl["current"] = glossary.is_current(d, q.app.store.load(pid))
    except ValueError:
        gl["current"] = False
    return gl


def get_translation(q, pid, d):
    tr, ja = translate.view(d, load(q.app, pid))
    return {**tr, "ja": ja}


def get_audio(q, pid, d):
    try:
        return audio_view(d, q.app.store.load(pid))
    except ValueError:
        return audio.status(d)


def get_marks_export(q):
    pid = q.one("paper")
    if pid:
        paper_dir(q, pid)
    return web.Reply(q.app.marks_markdown(pid), type="text/markdown; charset=utf-8")


def get_lookup(q):
    res = q.app.lookup(q.one("w", ""), q.one("paper"))
    res["registered"] = bool(res["found"]) and q.app.vocab.has(res["headword"])
    return res


def get_word_audio(q):
    app = q.app
    try:
        p = audio.word_audio(app.store.root / "words", q.one("w", ""), app.cfg["voice"], app.cfg["rate"])
    except Exception as e:
        raise web.Fail(str(e), 500) from None
    if not p:
        raise web.Fail("w（単語）が要る", 400)
    return web.File(p, "audio/mp4")


def get_qr(q):
    from share import qr_svg
    t = q.one("t", "")[:500]
    if not t:
        raise web.Fail("t が空", 400)
    return web.Reply(qr_svg(t), type="image/svg+xml")


def make_bundle(q, ids) -> Path:
    try:
        return q.app.make_bundle(ids)
    except KeyError:
        raise web.Fail(NONE, 404) from None


def get_bundle(q):
    z = make_bundle(q, [x for x in q.one("papers", "").split(",") if x])
    return web.File(z, "application/zip", download=z.name)


def post_reextract(q, pid, d):
    meta = q.app.store.reextract(pid)
    q.app.start_audio(pid, force=True)
    q.app.start_translate(pid, force=True)
    return meta


def post_audio(q, pid, d):
    started = q.app.start_audio(pid, force=True)
    return {"started": started, **audio.status(d)}


def post_reveal(q, pid, d):
    (d / "export").mkdir(exist_ok=True)
    reveal_folder(d / "export")
    return {"opened": str(d / "export")}


def post_sections(q, pid, d):
    app, b = q.app, q.json
    try:
        translate.remember(d, app.store.load(pid))       # 番号がずれる前の訳を原文ごとに控える
        paper = app.store.edit_sections(pid, str(b.get("op", "")), b.get("sec"), b.get("sentence"),
                                        b.get("title"), bool(b.get("take")))
    except ValueError as e:
        raise web.Fail(str(e), 400) from None
    return paper_payload(app, pid, d, paper)


def post_ai_fix(q, pid, d):
    act, task = q.json.get("action"), q.json.get("task")
    try:
        if act == "start":
            return q.app.start_ai_fix(pid, task if task in ("fix", "quiz") else "fix")
        if act == "stop":
            return {"stopped": q.app.aifix.stop(pid, d)}
    except RuntimeError as e:
        raise web.Fail(str(e), 409) from None
    raise web.Fail("action は start か stop", 400)


def post_paper_folder(q, pid, d):
    try:
        return q.app.folders.put(pid, q.json.get("folder") or None)
    except ValueError as e:
        raise web.Fail(str(e), 400) from None


def post_folders(q):
    try:
        return q.app.folders.edit(str(q.json.get("op", "")), q.json.get("name"), q.json.get("to"))
    except ValueError as e:
        raise web.Fail(str(e), 400) from None


def begin_jobs(app, meta: dict) -> dict:
    """取り込んだらすぐ音声・訳・用語集をまとめて作る"""
    app.start_audio(meta["id"])
    app.start_translate(meta["id"])
    app.start_glossary(meta["id"])
    return meta


def post_import_text(q):
    title, text = q.json.get("title", ""), q.json.get("text")
    if not isinstance(text, str) or not isinstance(title, str):
        raise web.Fail("text（文字列）が要る", 400)
    try:
        meta = q.app.store.import_text(title, text)
    except ValueError as e:
        raise web.Fail(str(e), 400) from None
    return begin_jobs(q.app, meta)


def post_import(q):
    """本文は PDF のバイト列。大きいので、読みながら一時のファイルに書く"""
    app = q.app
    if not q.length:
        raise web.Fail("PDF が空か大きすぎる", 400)
    name = Path(unquote(q.headers.get("X-Filename") or "upload.pdf")).name
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            tmp = Path(f.name)
            head = part = q.read(web.CHUNK)
            while part:
                f.write(part)
                part = q.read(web.CHUNK)
        if not head.startswith(b"%PDF"):
            raise web.Fail("PDF ではない", 400)
        prog = {"active": True, "name": name, "page": 0, "pages": 0, "ocr": 0,
                "started_at": datetime.now().isoformat(timespec="seconds")}
        app.importing = prog

        def on_page(n, total, ocr):
            prog.update(page=n, pages=total, ocr=prog["ocr"] + (1 if ocr else 0))

        try:
            mtime = None                                 # 画面が送る元のファイルの日付（ミリ秒）。ダウンロードした日として使う
            try:
                mtime = int(q.headers.get("X-File-Mtime") or 0) / 1000 or None
            except ValueError:
                pass
            meta = app.store.import_pdf(tmp, name, on_page, file_mtime=mtime)
        except Exception as e:                           # 壊れた PDF など
            raise web.Fail(f"取り込めなかった: {e}", 422) from None
        finally:
            app.importing = {"active": False}
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
    return begin_jobs(app, meta)


def post_pronounce(q):
    if not isinstance(q.json.get("rules"), list):
        raise web.Fail("rules（配列）が要る", 400)
    return {"rules": q.app.pron.save(q.json["rules"])}


def post_pronounce_preview(q):
    t = str(q.json.get("text", "")).strip()[:400]
    if not t:
        raise web.Fail("text が空", 400)
    try:
        return q.app.preview(t)
    except Exception as e:                               # say / afconvert が無いなど
        raise web.Fail(str(e), 500) from None


def get_preview(q):
    if not re.fullmatch(r"[0-9a-f]{20}\.m4a", q.rest):
        raise web.Fail(NONE, 404)
    return send_file(q.app.store.root / "preview", q.rest, "audio/mp4")


def post_feedback(q):
    try:
        return q.app.send_feedback(q.json)
    except feedback.FeedbackError as e:
        raise web.Fail(str(e), 502) from None
    except (ValueError, KeyError, TypeError) as e:
        raise web.Fail(f"形が正しくない: {e}", 400) from None


def post_position(q):
    paper_dir(q, str(q.json.get("paper_id", "")))
    try:
        return q.app.state.set_position({k: q.json.get(k) for k in ("paper_id", "sentence", "section", "item_id",
                                                                    "offset", "done", "total")})
    except (ValueError, TypeError) as e:
        raise web.Fail(str(e), 400) from None


def post_mark_toggle(q):
    app, pid, sentence = q.app, str(q.json.get("paper_id", "")), q.json.get("sentence")
    try:
        app.store.paper_dir(pid)
    except KeyError:
        sentence = None
    if not isinstance(sentence, str) or not sentence.strip():
        raise web.Fail("paper_id と sentence が要る", 400)
    mark = app.state.toggle_mark(pid, sentence, q.json.get("section"))
    return {"mark": mark, "marks": app.state.marks(pid)}


def post_mark_note(q):
    m = re.fullmatch(r"([0-9a-f]{32})/note", q.rest)
    if not m:
        raise web.Fail(NONE, 404)
    try:
        return q.app.state.set_note(m.group(1), str(q.json.get("note", "")))
    except KeyError:
        raise web.Fail(NONE, 404) from None


def post_vocab_add(q):
    app, b = q.app, q.json
    res = app.lookup(str(b.get("w", "")), b.get("paper"))   # 画面から来た意味は使わず、ここで引き直す
    if not res["found"]:
        raise web.Fail("辞書に無い語は登録できない", 400)
    res["vocab_id"] = app.vocab.record(res, b.get("paper"), b.get("sec"), b.get("sentence"),
                                       app.audio_ref(b.get("paper"), b.get("sentence")))
    res["registered"] = True
    return res


def post_vocab_delete(q):
    m = re.fullmatch(r"(\d+)/delete", q.rest)
    if not m:
        raise web.Fail(NONE, 404)
    return {"deleted": q.app.vocab.delete(int(m.group(1)))}


def post_review_answer(q):
    app, b = q.app, q.json
    if b.get("rating") not in (1, 2, 3, 4) or not isinstance(b.get("headword"), str):
        raise web.Fail("headword と rating(1-4) が要る", 400)
    try:
        app.vocab.answer(b["headword"], b["rating"])
    except KeyError:
        raise web.Fail(NONE, 404) from None
    return app.fix_refs(app.vocab.queue())


def post_review_undo(q):
    app = q.app
    undone = app.vocab.undo()
    queue = app.vocab.queue()
    if undone:
        queue["card"] = app.vocab.card_view(undone)      # 取り消した語をもう一度出す
    return {**app.fix_refs(queue), "undone": undone}


def post_progress(q):
    if not q.length:
        raise web.Fail("空か大きすぎる", 400)
    try:
        return q.app.merge_progress(q.read())
    except (ValueError, KeyError, TypeError) as e:
        raise web.Fail(str(e), 400) from None


def post_share_start(q):
    z = make_bundle(q, q.json.get("papers") or [])
    try:
        return q.app.share.start(z, q.app.cfg["pwa_url"])
    except RuntimeError as e:
        raise web.Fail(str(e), 503) from None


def post_share_stop(q):
    q.app.share.stop()
    return {"active": False}


SITE = web.Site("paper_reader", code_version(), HERE / "assets", [
    web.get("/index.html", lambda q: web.File(HERE / "assets" / "index.html")),
    web.get("/api/health", lambda q: {"ok": True, "data_root": str(q.app.store.root)}),   # start.command・start_win.py が見る
    web.get("/api/config", get_config),
    web.post("/api/config", post_config),
    web.get("/api/papers", get_papers),
    web.get("/api/papers/*", by_paper({
        "": lambda q, pid, d: paper_payload(q.app, pid, d, load(q.app, pid)),
        "figures": get_figures, "ai_prompt": get_ai_prompt, "ai_fix": lambda q, pid, d: get_ai_fix_of(q.app, d),
        "quiz": get_quiz, "glossary": get_glossary, "translation": get_translation, "audio": get_audio,
    }, {"figures": (r"[A-Za-z0-9_\-]+\.png", "image/png"),
        "audio": (r"[A-Za-z0-9_]+\.m4a", "audio/mp4"), "export": (r"[A-Za-z0-9_]+\.m4a", "audio/mp4")})),
    web.post("/api/papers/*", by_paper({
        "reextract": post_reextract, "audio": post_audio, "reveal": post_reveal,
        "translate": lambda q, pid, d: {"started": q.app.start_translate(pid, force=True)},
        "sections": post_sections, "ai_fix": post_ai_fix, "folder": post_paper_folder,
    })),
    web.get("/api/folders", lambda q: q.app.folders.get()),
    web.post("/api/folders", post_folders),
    web.get("/api/import", lambda q: q.app.importing),
    web.post("/api/import", post_import, body="application/pdf", limit=MAX_UPLOAD),
    web.post("/api/import_text", post_import_text, limit=MAX_TEXT),
    web.get("/api/pronounce", lambda q: {"rules": q.app.pron.rules()}),
    web.post("/api/pronounce", post_pronounce),
    web.post("/api/pronounce/preview", post_pronounce_preview),
    web.get("/api/preview/*", get_preview),
    web.get("/api/feedback", lambda q: {"repo": q.app.cfg["feedback_repo"], "account": q.app.cfg["feedback_account"],
                                        "version": code_version()}),
    web.post("/api/feedback", post_feedback, limit=MAX_TEXT, empty=False),   # 空の本文で空の Issue を作らない
    web.post("/api/position", post_position),
    web.get("/api/marks/export", get_marks_export),
    web.post("/api/marks/toggle", post_mark_toggle),
    web.post("/api/marks/*", post_mark_note),
    web.get("/api/lookup", get_lookup),
    web.get("/api/word_audio", get_word_audio),
    web.get("/api/vocab", lambda q: q.app.vocab.list()),
    web.post("/api/vocab/add", post_vocab_add),
    web.post("/api/vocab/*", post_vocab_delete),
    web.get("/api/review", lambda q: q.app.fix_refs(q.app.vocab.queue())),
    web.post("/api/review/answer", post_review_answer),
    web.post("/api/review/undo", post_review_undo),
    # 選んだファイルをそのまま送る。種類はファイルの名前で変わる（.json でなければ空のこともある）ので見ない。Origin は見る
    web.post("/api/progress", post_progress, body="file", limit=MAX_TEXT, check_type=False),
    web.get("/api/bundle", get_bundle),
    web.get("/api/share", lambda q: q.app.share.status()),
    web.post("/api/share/start", post_share_start),
    web.post("/api/share/stop", post_share_stop),
    web.get("/api/qr", get_qr),
], port=8796, static_at="/assets/",
    csp=web.CSP_BANG)                                    # 同じ場所だけ＋「!」の対話の送り先。画面はほかの所を読み込まない


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    SITE.add_arguments(ap)                               # --port・--no-open・--idle-minutes
    ap.add_argument("--config", type=Path, default=None)
    a = ap.parse_args(argv)

    def build():
        app = App(a.config)
        app.log.install_hooks()
        return app

    def started(app, port):
        app.log.start_info(sys.argv, {"port": port, "data_root": "<data>", "voice": app.cfg["voice"], "rate": app.cfg["rate"],
                                      "feedback_repo": app.cfg["feedback_repo"]})
        app.resume_pending()

    # もう動いている自分は、論文の置き場で見分ける（--config が違っても、中の data_root が同じなら同じ物）
    return SITE.run(a, build, started=started, home=load_config(a.config)["data_root"])


if __name__ == "__main__":
    sys.exit(main())
