# web_server.py - 手元だけで使う app のサーバーの土台（private 用。ログインのある app・公開する app には使わない）
# 正本は app_dev/dev_tools/shared_modules/modules/web_server/web_server.py。各 app はそのまま写して使う（直すときは正本を直して写し直す）。
# 標準ライブラリだけ。Python 3.9 以上。Mac と Windows の両方。元は word_book・paper_coach・folder_notes・pdf_editor の server.py（2026-12-26）。
#
# 使い方:
#   import web_server as web
#
#   def today(req):                       # 受け口の関数は、頼みを受けて返事を返すだけ
#       return req.app.today(req.one("new"))                     # dict・list は JSON で返る
#   def word_ja(req):
#       return req.app.word_ja(req.json.get("k"), req.json.get("ja"))
#
#   SITE = web.Site("word_book", APP_VERSION, HERE / "static",
#                   [web.get("/api/today", today), web.post("/api/word/ja", word_ja)],
#                   csp=web.CSP_BANG,     # 必ず書く。書かなければ起動で止まる（下の「CSP」）
#                   port=8816, errors=(core.StoreError,))
#   SITE.add_arguments(parser)            # --port・--no-open（idle_stop.py が隣にあれば --idle-minutes も）
#   sys.exit(SITE.run(args, build))       # build() は app の中身を作って返す。もう動いているときは呼ばない
#
# 部品が受け持つ物:
#   待ち受けは 127.0.0.1 だけ（変える口は無い）／Host の確認（全部の頼み）／Origin の確認（書き換える頼みと、受け口を読む頼み）／
#   本文の大きさ・種類・JSON／守りの頭の行（nosniff・CSP・no-store ほか）／画面のファイル（フォルダの外・. で始まる物・決めた種類でない物は 404。
#   途中からの読み出し Range）／誤りの返事 {"error": "文"}／GET /api/meta（名前・版・pid）／POST …/api/alive（idle_stop。これも Host と Origin を先に確かめる）／
#   口探し・同じ版がもう動いていれば開くだけ・違う版なら入れ替え・置き場の違う同じ名前の app には触れない／合図（SIGTERM・Ctrl+C など）での終了。
#   記録には、受け口の名前と誤りの種類だけを書く。頼みの中身・道筋・ファイルの場所は書かない。
#   断る順は、403（Host・Origin）→ 404（道筋）→ 411（長さ）→ 413（大きさ）→ 415（種類）→ 400（中身）。無い方法は、標準の部品の 501 のまま。
#   鍵は持たない。頼みは同時に来る。読む受け口（GET・HEAD）でも中で保存するなら、app が鍵をかける。
#
# CSP（画面が読み込める物・送れる先の決まり）は、app が必ずどれかを書く:
#   csp=web.CSP_BANG                       同じ場所だけ＋data: の画像＋その場の <style>＋「!」の対話の送り先（127.0.0.1:8934）
#   csp={}                                 「!」の送り先も無い、いちばん固い形
#   csp={"connect-src": [web.ISSUE_HUB, "http://…"]}   いちばん固い形に足す
#   inline_style=False                     その場の <style> と style="…" も断る（csp と一緒に書く）。dialog.js・feedback.js など、<style> を足す部品を使う app では使えない
#   csp_narrow={"default-src": ["'none'"], "img-src": ["'self'", "data:"]}   csp の形より狭くする（csp と一緒に書く）。書いた種類だけを、その並びに置き換える。
#                                          [] は 'none'。元の並びに無い語を書くなど、1 か所でも広がる書き方は、起動で止まる
#   PDF（application/pdf）の返事だけは、frame-ancestors が 'self' になる（自分の画面の枠の中で見せられるように）。関数が自分で CSP を書いた返事は、そのまま
#   csp=None                               送らない（今まで送っていない app を、動きを変えずに組み替えるとき）
#
# 受け口（道筋は字のまま比べる。最後を /* にすると、その下を全部受けて、残りが req.rest に入る）:
#   get(道筋, 関数)                                   読むだけ
#   post(道筋, 関数, body="json", limit=None)         書き換える。body に "application/pdf" などを書くと、本文は req.read() で受ける
#                                                     empty=False 空の本文も、種類と中身を見て断る（既定は {} と読む）
#                                                     check_type=False Content-Type を見ない（Origin の確認だけが頼りになる）
#                                                     wait=秒 本文の次の字を待つ秒（既定 30。長くても 600）。大きいファイルを遅いディスクから受ける受け口だけに書く
#   route("PUT", 道筋, 関数, …)                       ほかの方法（書き換える頼みとして扱う）
#   meta(more=None, local_apps=False)                 /api/meta に欄を足す・ほかの app の画面にも読ませるときだけ書く。more は (req) → dict
#   program(道筋, 関数, key=(頭の行, 鍵), …)           画面でないプログラム（起動口・MCP の道具など）だけが呼ぶ受け口。画面からは呼べない（下の「プログラム専用」）
#   raw(道筋, 関数)                                   守りを通したあと、req.handler（BaseHTTPRequestHandler）で app が自分で返す。
#                                                     例: web.raw("/api/ai/*", lambda req: req.app.ai.handle(req.handler))
#   関数の返す物: dict・list・None（{} になる）か Reply(中身, 状態, type=, headers=, download=) か File(場所)
#   断るとき: raise Fail("文", 状態, ほかの欄=値)。app の例外は errors に渡す（(型, …) なら字は str(e)・番号は e.status（無ければ 400）。
#   {型: 例外 → Fail の関数} なら、番号と字を app が決める。OSError なども替えられる）
#   断りと誤りを app の記録に残す: on_refuse=関数 (受け口, 方法, 状態, 文)。受け口は決めた名前（"/api/word/*" など）で、来た道筋・問い合わせの字・
#     本文は渡さない。受け口の無い道筋は "画面のファイル"、Host の断りは "断り"。文は、app が Fail に書いた字のまま
#   思わぬ例外: 500 と決まった字を返し、applog.write_crash に、中身を除いて渡す。渡し方を替えるなら on_crash=関数 (例外, 受け口の名前)
#
# プログラム専用の受け口：ほかの受け口は、Origin の無い書き込みを断る。それを app 全体でゆるめず（allow_no_origin）、決めた受け口だけを、鍵を持つプログラムに開く:
#   web.program("/claude/read", 関数, key=("X-Claude-Key", lambda app: app.claude_key))       # 鍵は字か、app を受けて字を返す関数
#   - 通すのは、Host が手元の物で、ブラウザの付ける頭の行（Origin・Referer・Cookie・Sec- で始まる物）が 1 つも無く、鍵の頭の行が 1 つだけあって合うとき。
#     ほかは全部 403。Node の fetch は Sec-Fetch-Mode を付けるので通らない（http.request を使う）。
#   - 鍵の字が空なら、起動で止まる。関数の返した物が空・字でないときは、いつも断る。頭の行の名前は X- で始める。
#   - 鍵を作る・置く・替えるのは app。当てられない字にする（secrets.token_urlsafe(32) など）。部品は、返事にも記録にも書かない。
#   - method="GET" なら読む受け口。body・limit・empty・check_type・wait は post と同じ。
#
# 終わり方: 新しい頼みを受けるのをやめる → on_stopping(app) → 途中の頼みを待つ（3 秒まで）→ on_close(app)
#   run(args, build, close, on_stopping=関数)   待つ前にすぐ止めたい事（見せるのをやめる、など）を書く。1 回だけ呼ぶ。中で誤りが出ても、終わる手順は続く。
#                                          途中の頼みはまだ動いているので、そこで使う物（保存先など）は片付けない。片付けは on_close に書く
#
# もう動いている自分の見分け方は、/api/meta の返事（既定。置き場の違う同じ名前の app は、別の物と見る＝開かない・止めない）。
#   run(args, build, home=記録の置き場)     記録の置き場で見分ける。引数を読んだあとに決まるなら、ここで渡す（Site(home=) でも同じ）
#   home を書かないとき                     app のフォルダと、既定から変えた引数（--data-dir・--config など。--port・--no-open・--idle-minutes は除く）で見分ける。
#                                          環境変数や設定ファイルの中身で記録の置き場が変わる app は、それでは分からないので home を必ず書く
#   who=関数 (site, 口) → {"version": …, "pid": …} か None   app が自分で見分ける
#   who=None                               二重起動を見ない（ふさがっていたら次の口で開く）
# 口の探し方:
#   run(args, build, search=False)         次の口を探さない。決めた口がふさがっていたら、終了コード 1 で終わる
#   run(args, build, page=関数)             開く住所を app が決める（1 回だけ使える券の付いた住所など）。関数は (口, app) を受け、"/open?t=…" のように / で始まる道筋を返す。
#                                          もう動いている自分を開くときも呼ぶ。そのとき app は None（動いている方に、app が program の受け口で聞く）。
#                                          開くのは、いつも自分の口。道筋は画面にも記録にも出さない。--no-open のときは呼ばない（起動口 launch では "server_opens": true と書く）
#   run(args, build, avoid=(4260,))        その口では開かない。そこで動いている物も、見ない・止めない（試しの画面が本番の口に入らないように）
#
# 前の試験が make_server(0, app) などを使うときは、app に薄い入り口を残せる:
#   def make_server(port, app, search=True): return SITE.server(port, app, search)      # httpd.server_address・httpd.app が使える
#
# ゆるめるとき（既定がいちばん固い。app の側に、わけと一緒に書く）:
#   types={".zip": "application/zip"}      画面のファイルとして出してよい種類を足す
#   hidden=True                            . で始まる物とその下も出す（人のフォルダをそのまま見せる app だけ）。.git とその下は、つづりを変えても・リンクでも断る
#   unknown=True                           種類を決めていないファイルも出す。中身は開かず、保存になる（application/octet-stream ＋ attachment ＋ nosniff）
#                                          hidden と unknown を両方書くと .env なども出る。app のフォルダでなく、人に見せると決めたフォルダにだけ使う
#   allow_no_origin=True                   Origin の無い書き込み（ほかのプログラムや curl から）を受ける。ブラウザはいつも付けるので、ふつうは要らない
#   get(道筋, 関数, local_apps=True)       その受け口だけ、この機械のほかの app の画面（127.0.0.1・localhost のほかの口）からも読ませる
#   get("/…/*", 関数, sandbox_parts=True)  sandbox の CSP で出した HTML が、隣の画像・CSS・JS・フォントを読めるようにする（下の「sandbox」）
#   max_body=…・limit=…                    本文の上限（既定 1 MB）
#
# 人のフォルダの中の HTML を、script の動く形で開かせるとき：app の画面と同じ口で出さない。同じ口だと、その script が app の受け口
# （保存・削除など）を、自分の画面と同じに呼べて、Origin の確認が効かない。CSP を場所ごとにゆるめても同じ（同じ口のほかの画面を開いて使える）ので、
# その指定は作っていない。受け口の無い Site をもう 1 つ、別の口で動かす。ブラウザは別のページとして扱う:
#   FILES = web.Site("app_files", APP_VERSION, フォルダ, [], csp=…, static_at="/", hidden=True, unknown=True)     # 名前は app と違う物
#   def build(): files = FILES.beside(8850); …                 # files.url（"http://127.0.0.1:8850/"）を画面に渡して、リンクの先にする
#   SITE.run(args, build, on_close=lambda app: files.stop())     # 終わるとき
#
# sandbox：1 つの HTML を、app の受け口に触れない形で見せるとき。関数が Content-Security-Policy: sandbox … を付けて返すと、ブラウザは別のページとして扱う。
# そのままでは隣の画像・CSS・JS も断られるので、受け口に sandbox_parts=True と書く:
#   web.get("/api/file/*", 関数, sandbox_parts=True)       # 関数は inside(フォルダ, req.rest) の File を返し、.html・.svg に sandbox を付ける
#   - sandbox を付けた返事は、/api/file/~<札>/… へ開き直す。札は起動ごとに変わる当てられない字。隣のファイルは相対の道筋なので、札を引き継ぐ。
#     関数の req.rest には、札を入れない。
#   - 札の付いた住所からの GET だけ、画像・CSS・JS・フォントの返事を渡す。HTML・JSON・PDF・動画と、fetch・枠での読み取り、書き込みは断る。
#   - 隣へのリンクは、クリックするとタブで開く（元の HTML から中身は読めない）。開くのは、sandbox を付けた HTML・SVG（allow-same-origin のある物は断る）と、
#     PDF・字（text/plain）・画像。sandbox を付け忘れた HTML・SVG とほかの種類は断る。target="_blank" は、関数が付けた sandbox に allow-popups があるときだけ動く。
#   - よそのサイトから読める範囲：札を知らなければ、広がらない。札を知るのは、開いた HTML の中の script だけ。その script が外へ送る（sandbox は、外への
#     送信を止めない）と、送り先のサイトは、app が終わるまで、この受け口の画像・CSS・JS・フォントを読める。
#   - / で始まる道筋・../ で受け口の外に出る道筋の隣のファイルは、札を引き継げないので読めない。リンクも同じ。
from __future__ import annotations

import errno
import hashlib
import hmac
import http.client
import json
import logging
import os
import re
import secrets
import signal
import socket
import socketserver
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

try:
    import applog
except ImportError:
    applog = None
try:
    import idle_stop
except ImportError:
    idle_stop = None

logger = applog.logger if applog else logging.getLogger("web_server")

HOST = "127.0.0.1"
ISSUE_HUB = "http://127.0.0.1:8934"        # 「!」の対話の送り先（feedback.js の既定）
PORT_TRIES = 50
MAX_BODY = 1024 * 1024
BODY_WAIT = 30.0                           # 本文の次の字を待つ秒（受け口ごとに変えるなら wait=）
MAX_WAIT = 600.0                           # wait= の上限。待ち続ける形は作らない
CLOSE_WAIT = 3.0                           # 終わるとき、途中の頼みを待つ秒
CHUNK = 256 * 1024
JSON_TYPE = "application/json; charset=utf-8"

TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": JSON_TYPE, ".txt": "text/plain; charset=utf-8", ".svg": "image/svg+xml",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".ico": "image/x-icon",
    ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf", ".wasm": "application/wasm",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".mp4": "video/mp4", ".webm": "video/webm",
}
# style の 'unsafe-inline' は、共通の部品（dialog.js・feedback.js など）が <style> を足すために要る。script は自分のファイルだけ
CSP = {"default-src": ["'self'"], "script-src": ["'self'"], "style-src": ["'self'", "'unsafe-inline'"], "img-src": ["'self'", "data:", "blob:"],
       "connect-src": ["'self'"], "object-src": ["'none'"], "base-uri": ["'none'"], "form-action": ["'self'"], "frame-ancestors": ["'none'"]}
CSP_BANG = {"connect-src": [ISSUE_HUB]}
CSP_MORE = ("font-src", "media-src", "worker-src", "frame-src", "child-src", "manifest-src")
CSP_NEXT = {"worker-src": ("child-src", "script-src"), "frame-src": ("child-src",)}      # 書いていない種類が、default-src の前に従う種類
MESSAGES = {
    "host": "この画面は、この機械のブラウザからだけ開けます。",
    "read": "ほかのページからは読めません。",
    "write": "ほかのページからの書き込みは受け付けません。",
    "program": "この受け口は、画面からは使えません。",
    "none": "そのページはありません。",
    "length": "書き込みの長さが分かりません。",
    "large": "一度に送る量が多すぎます。",
    "type": "書き込みの形式が違います。画面を再読み込みしてください。",
    "json": "送られた中身を読めませんでした。画面を再読み込みしてください。",
    "slow": "送られた中身が途中で止まりました。もう一度試してください。",
    "disk": "保存できませんでした。ディスクの空きを確かめてから、もう一度試してください。",
    "disk_read": "読み込めませんでした。もう一度試してください。",
    "broken": "うまく処理できませんでした。画面を再読み込みして、もう一度試してください。",
}


class Fail(Exception):
    """画面に出す文を持つ断り。raise Fail("文", 404, code="x")"""

    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = str(message), int(status), extra


class _Gone(Exception):
    """相手がつながりを切った"""


class Reply:
    def __init__(self, body=None, status=200, type=None, headers=None, download=None):
        if isinstance(body, (bytes, bytearray)):
            self.body, self.type = bytes(body), type or "application/octet-stream"
        elif isinstance(body, str):
            self.body, self.type = body.encode("utf-8"), type or TYPES[".txt"]
        elif body is None or isinstance(body, (dict, list)):
            self.body, self.type = json.dumps({} if body is None else body, ensure_ascii=False).encode("utf-8"), type or JSON_TYPE
        else:
            raise TypeError("返事にできない型")
        self.status, self.headers = status, dict(headers or {})
        _name_download(self.headers, download)


class File:
    """1 つのファイルを返す（途中からの読み出しも受ける）。道筋の確かめは、呼ぶ前に inside() でする"""

    def __init__(self, path, type=None, headers=None, download=None):
        self.path, self.headers = Path(path), dict(headers or {})
        self.type = type or TYPES.get(self.path.suffix.lower(), "application/octet-stream")
        _name_download(self.headers, download)


def _name_download(headers, name):
    if name:
        plain = name.isascii() and name.isprintable() and not set(name) & set('"\\')
        headers["Content-Disposition"] = 'attachment; filename="%s"' % name if plain else "attachment; filename*=UTF-8''" + quote(name, safe="")


def inside(root, rel, hidden=False):
    """root の中の、rel（URL の道筋の残り。%xx は戻してから渡す）のファイル。外に出る道・. で始まる物・無い物は None。
    hidden=True なら . で始まる物も返す（.. と、.git とその下は None のまま）"""
    if "\\" in rel or "\x00" in rel or ":" in rel:       # : は Windows の別のドライブと、ファイルの裏の流れ
        return None
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or (not hidden and any(p.startswith(".") for p in parts)):
        return None
    try:
        base = Path(root).resolve()
        target = base.joinpath(*parts).resolve()         # 外を指すリンクも、ここで外と分かる
        if base not in target.parents or not target.is_file():
            return None
        return None if hidden and (_in_git(base, base.joinpath(*parts)) or _in_git(base, target)) else target
    except (OSError, ValueError):                        # 長すぎる名前など
        return None


def _in_git(base, path):
    """base の下の path が、.git かその下か。字でなく物で比べる（.GIT のような別のつづりも同じ物になる機械がある）"""
    while path != base:
        git = path.parent / ".git"
        if path.name.lower() == ".git" or (git.exists() and path.samefile(git)):
            return True
        path = path.parent
    return False


class _Route:
    def __init__(self, method, path, fn, body="json", limit=None, raw=False, empty=True, check_type=True, local_apps=False, sandbox_parts=False, wait=None, key=None):
        self.method, self.path, self.fn, self.body, self.limit, self.raw = method.upper(), path, fn, body, limit, raw
        self.empty, self.check_type, self.local_apps, self.sandbox_parts = empty, check_type, local_apps, sandbox_parts
        self.wait, self.key = wait, key
        if wait is not None and (isinstance(wait, bool) or not isinstance(wait, (int, float)) or not 0 < wait <= MAX_WAIT):
            raise ValueError("wait は、0 より大きく %d までの秒：%s" % (MAX_WAIT, path))
        if not path.startswith("/") or "?" in path or "*" in path.removesuffix("/*"):
            raise ValueError("道筋の書き方が違う：%s" % path)
        if path == "/api/alive":
            raise ValueError("%s は部品が受け持つ" % path)
        if sandbox_parts and not path.endswith("/*"):
            raise ValueError("sandbox_parts は、最後が /* の道筋に書く：%s" % path)


def get(path, fn, local_apps=False, sandbox_parts=False):
    return _Route("GET", path, fn, local_apps=local_apps, sandbox_parts=sandbox_parts)


def post(path, fn, body="json", limit=None, empty=True, check_type=True, wait=None):
    return _Route("POST", path, fn, body, limit, empty=empty, check_type=check_type, wait=wait)


def route(method, path, fn, body="json", limit=None, empty=True, check_type=True, wait=None):
    if method.upper() in ("GET", "HEAD"):
        raise ValueError("読む受け口は get で書く")
    return _Route(method, path, fn, body, limit, empty=empty, check_type=check_type, wait=wait)


def program(path, fn, key, method="POST", body="json", limit=None, empty=True, check_type=True, wait=None):
    """画面でないプログラムだけが呼ぶ受け口。key は (頭の行の名前, 鍵の字か、app を受けて鍵の字を返す関数)"""
    try:
        name, value = key
    except (TypeError, ValueError):
        raise ValueError("key は (頭の行の名前, 鍵) で書く：%s" % path) from None
    if not isinstance(name, str) or not re.fullmatch(r"[Xx]-[A-Za-z0-9-]+", name):
        raise ValueError("鍵の頭の行の名前は X- で始める：%s" % path)
    if not callable(value) and not _key_ok(value):
        raise ValueError("鍵が空か、頭の行に書けない字がある：%s" % path)
    return _Route(method, path, fn, body, limit, empty=empty, check_type=check_type, wait=wait, key=(name, value))


def _key_ok(value):
    """鍵に使える字か（空・空白・頭の行に書けない字は使えない）"""
    return isinstance(value, str) and re.fullmatch(r"[!-~]+", value) is not None


def raw(path, fn, limit=None, wait=None):
    return _Route("*", path, fn, None, limit, raw=True, wait=wait)


def meta(more=None, local_apps=False, path="/api/meta"):
    """名前・版・pid を返す受け口。more の欄と置き場の印は、ほかの app の画面には渡さない"""
    def answer(req):
        site = req.handler.site
        own = {"app": site.name, "pid": os.getpid(), "version": site.version}
        if req.other:
            return own
        return Reply(dict(more(req) if more else {}, **own), headers={"X-App-Root": site.root_id})
    return get(path, answer, local_apps)


class _Body:
    """本文。決めた長さより先（次の頼み）は読ませない"""

    def __init__(self, handler, length, wait=None):
        self.handler, self.file, self.left, self.wait = handler, handler.rfile, length, wait or BODY_WAIT

    def read(self, n=-1):
        out = b""
        want = self.left if n is None or n < 0 else min(n, self.left)
        while len(out) < want:
            part = self._some(self.file.read1, min(CHUNK, want - len(out)))
            out += part
        return out

    def readline(self, n=-1):
        return self._some(self.file.readline, self.left if n is None or n < 0 else min(n, self.left)) if self.left else b""

    def _some(self, fn, n):
        sock = self.handler.connection
        sock.settimeout(self.wait)
        try:
            part = fn(n)
        except socket.timeout:
            raise Fail(self.handler.site.messages["slow"], 408) from None
        except OSError:
            raise _Gone() from None
        finally:
            try:
                sock.settimeout(None)
            except OSError:
                pass
        if not part:
            raise _Gone()
        self.left -= len(part)
        return part


class Request:
    """受け口の関数が受ける物"""

    def __init__(self, handler, path, rest, body, other=None):
        self.handler, self.path, self.rest, self._body = handler, path, rest, body
        self.app, self.method, self.headers = handler.server.app, handler.command, handler.headers
        self.query = parse_qs(urlsplit(handler.path).query, keep_blank_values=True)
        self.json = {}
        self.other = other                               # local_apps の受け口を読んでいる、ほかの app の画面の Origin（自分の画面なら None）

    def one(self, name, default=None):
        """?name=… の 1 つ目。無いか空なら default"""
        return next((v for v in self.query.get(name, []) if v), default)

    def all(self, name):
        return list(self.query.get(name, []))

    @property
    def length(self):
        return self._body.left

    def read(self, n=-1):
        """JSON でない本文。大きい物は read(n) を、空が返るまでくり返す"""
        return self._body.read(n)


def _places(exc):
    """誤りの種類と、起きた所（ファイルの名前と行だけ）。文・値・場所は、中身が入りうるので書かない"""
    out = []
    while exc is not None and len(out) < 5:
        at = " < ".join("%s:%d %s" % (Path(f.filename).name, f.lineno, f.name) for f in reversed(traceback.extract_tb(exc.__traceback__)[-12:]))
        no = getattr(exc, "errno", None)
        out.append("%s%s %s" % (type(exc).__name__, "（%s）" % errno.errorcode.get(no, no) if isinstance(no, int) else "", at))
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return "\n  もと: ".join(out)


class Crash(Exception):
    """記録に残す、中身を除いた誤り"""


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    site = None                                          # Site が子クラスを作って入れる

    def version_string(self):
        return self.site.name

    def log_message(self, fmt, *args):                   # 1 件ごとの通信は記録しない（道筋に中身が入りうる）
        pass

    # ---- 返す ----
    def send_response_only(self, code, message=None):
        self._named, self._started, self._pdf = set(), True, False
        super().send_response_only(code, message)

    def send_header(self, keyword, value):
        if "\r" in str(value) or "\n" in str(value) or "\r" in keyword or "\n" in keyword:
            raise ValueError("頭の行に改行がある")
        self._named.add(keyword.lower())
        if keyword.lower() == "content-type":
            self._pdf = str(value).split(";")[0].strip().lower() == "application/pdf"
        super().send_header(keyword, value)

    def end_headers(self):
        """守りの頭の行。app や、ほかの部品（idle_stop・ai_chat_backend）が自分で書いた物があれば、それを使う"""
        for k, v in self.site.headers.items():
            if k.lower() not in self._named:
                if self._pdf and k.lower() == "content-security-policy":        # 'none' だと、Chrome は自分の画面の枠の中でも PDF を出さない
                    v = v.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
                self.send_header(k, v)
        super().end_headers()

    def handle_expect_100(self):
        self.wfile.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        return True

    def _write(self, reply, close=False):
        fh = None
        try:
            status, headers = reply.status if isinstance(reply, Reply) else 200, dict(reply.headers)
            if isinstance(reply, File):
                fh = open(reply.path, "rb")
                size = os.fstat(fh.fileno()).st_size
                start, count, status = self._range(size)
                headers["Accept-Ranges"] = "bytes"
                if status == 206:
                    headers["Content-Range"] = "bytes %d-%d/%d" % (start, start + count - 1, size)
                elif status == 416:
                    headers["Content-Range"] = "bytes */%d" % size
            else:
                count = len(reply.body)
            for k, v in headers.items():                 # 書き始めてから誤りにならないように、先に確かめる
                if any(c in "%s%s" % (k, v) for c in "\r\n"):
                    raise ValueError("頭の行に改行がある")
            try:
                self.send_response(status)
                self.send_header("Content-Type", reply.type)
                self.send_header("Content-Length", str(count))
                for k, v in headers.items():
                    self.send_header(k, v)
                if close:
                    self.send_header("Connection", "close")
                self.end_headers()
                if self.command == "HEAD":
                    return
                if fh is None:
                    self.wfile.write(reply.body)
                    return
                fh.seek(start)
                while count:
                    part = fh.read(min(CHUNK, count))
                    if not part:                         # 送る間に短くなった
                        self.close_connection = True
                        return
                    self.wfile.write(part)
                    count -= len(part)
            except OSError:
                raise _Gone() from None
        finally:
            if fh:
                fh.close()

    def _range(self, size):
        """（始まり, 長さ, 状態）。分からない書き方・いくつも並べた物は、全部を返す"""
        kind, _, text = (self.headers.get("Range") or "").strip().partition("=")
        a, dash, b = text.strip().partition("-")
        if kind.lower() != "bytes" or not dash or self.headers.get("If-Range") or not all(x == "" or (x.isascii() and x.isdigit()) for x in (a, b)) or not (a or b):
            return 0, size, 200
        if a and b and int(b) < int(a):
            return 0, size, 200
        start = int(a) if a else max(0, size - int(b))
        end = min(size - 1, int(b)) if a and b else size - 1
        if start > end:
            return 0, 0, 416
        return start, end - start + 1, 206

    # ---- 守り ----
    def _own(self):
        port = self.server.server_address[1]
        return ("127.0.0.1:%d" % port, "localhost:%d" % port)

    def _check_host(self):
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0].strip().lower() not in self._own():
            logger.warning("Host が手元のものでない頼みを断った")
            raise Fail(self.site.messages["host"], 403)

    def _check_origin(self, write, local_apps):
        """自分の画面からの頼みか。戻り値：local_apps の受け口を読ませる、ほかの手元の app の Origin"""
        origins = self.headers.get_all("Origin") or []
        if not origins:
            if write and not self.site.allow_no_origin:
                ok = False
            else:
                ok = (self.headers.get("Sec-Fetch-Site") or "same-origin").lower() in ("same-origin", "none")
        else:
            origin = origins[0].strip().lower()
            ok = len(origins) == 1 and origin in ["http://" + n for n in self._own()]
            if not ok and local_apps and not write and len(origins) == 1 and _local_origin(origin):
                return origins[0].strip()
        if not ok:
            logger.warning("ほかのページからの頼みを断った（%s）", "書き込み" if write else "読み取り")
            raise Fail(self.site.messages["write" if write else "read"], 403)
        return None

    def _check_program(self, key):
        """画面でないプログラムからの、鍵の合う頼みか"""
        name, value = key
        want, got = value(self.server.app) if callable(value) else value, self.headers.get_all(name) or []
        browser = any(k.lower() in ("origin", "referer", "cookie") or k.lower().startswith("sec-") for k in self.headers.keys())
        if browser or len(got) != 1 or not _key_ok(want) or not hmac.compare_digest(got[0].strip().encode("utf-8", "replace"), want.encode("utf-8")):
            logger.warning("プログラム専用の受け口への頼みを断った")
            raise Fail(self.site.messages["program"], 403)

    def _check_part(self, rest):
        """sandbox_parts の受け口で、隔てたページが隣のファイルを読む頼みか（住所の札は、呼ぶ前に確かめてある）"""
        origins = self.headers.get_all("Origin") or []
        if origins not in ([], ["null"]) or (not origins and (self.headers.get("Sec-Fetch-Site") or "").lower() != "cross-site"):
            return False
        return (self.headers.get("Sec-Fetch-Dest") or "image").lower() in _PART_DEST and _is_part(self.site.types.get(Path(rest).suffix.lower()))

    def _check_open(self):
        """隔てたページの中のリンクをクリックして、タブで開く頼みか（札は確かめてある）。枠の中（iframe）・fetch・script からは、この形にならない"""
        want = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
        return self.command == "GET" and self.headers.get("Origin") is None and all(
            [v.strip().lower() for v in self.headers.get_all(k) or []] == [w] for k, w in want.items())

    def _length(self, write):
        sizes = self.headers.get_all("Content-Length") or []
        if self.headers.get("Transfer-Encoding") is not None or len(sizes) > 1 or (sizes and not (sizes[0].strip().isascii() and sizes[0].strip().isdigit())) or (write and not sizes):
            raise Fail(self.site.messages["length"], 411)
        return int(sizes[0]) if sizes else 0

    def _unread(self):
        """まだ読んでいない本文の長さの見込み（切る前に読み捨てる分）"""
        size = (self.headers.get("Content-Length") or "0").strip()
        return int(size) if size.isascii() and size.isdigit() and self.headers.get("Transfer-Encoding") is None else CHUNK

    # ---- 受ける ----
    def _handle(self):
        self._started, self._drain_left = False, 0
        self.server.enter()
        try:
            try:
                reply, close = self._answer()
            except _Gone:
                raise
            except Exception as e:                       # Fail も、app の例外も、思わぬ誤りも
                reply, close = self.site.refuse(e, self._label, self.command), True
            if reply is not None and not self._started:
                try:
                    self._write(reply, close)
                except _Gone:
                    raise
                except Exception as e:                   # ファイルが無くなった・頭の行がおかしい
                    if self._started:
                        raise _Gone() from None
                    close = True
                    self._write(self.site.refuse(e, self._label, self.command), close)
            if close:
                self.close_connection = True
                self._drain()
        except (_Gone, OSError):
            self.close_connection = True
        finally:
            self.server.leave()

    do_GET = do_HEAD = do_POST = _handle               # ほかの方法は、受け口があるときだけ Site が足す

    def _drain(self):
        """読まなかった本文を少しだけ読み捨てる。残したまま切ると、断りの文が画面に届かないことがある"""
        left = min(self._drain_left, 8 * MAX_BODY)
        if left <= 0:
            return
        self.connection.shutdown(socket.SHUT_WR)
        self.connection.settimeout(0.5)
        end = time.monotonic() + 2
        while left > 0 and time.monotonic() < end:
            part = self.rfile.read1(min(CHUNK, left))
            if not part:
                return
            left -= len(part)

    def _answer(self):
        """（返事, つながりを切るか）。守りの順：Host・Origin 403 → 道筋 404 → 長さ 411 → 大きさ 413 → 種類 415 → 中身 400"""
        site, write, path = self.site, self.command not in ("GET", "HEAD"), self.path.split("?", 1)[0].split("#", 1)[0]
        self._label, self._drain_left = "断り", self._unread()
        self._check_host()
        if not path.startswith("/"):
            raise Fail(site.messages["none"], 400)
        found, rest = site.find("GET" if self.command == "HEAD" else self.command, path)
        self._label = found.path if found else self._label
        alive = idle_stop is not None and self.command == "POST" and idle_stop.is_alive_path(path)
        marked = part = opened = False
        if found and found.sandbox_parts:
            m = _MARK.match(rest)
            if m:
                rest, marked = rest[m.end():], secrets.compare_digest(m.group(1), site.mark)
            part = marked and self._check_part(rest)
            opened = marked and not part and self._check_open()
        program = found is not None and found.key is not None
        if program:
            self._check_program(found.key)
        other = self._check_origin(write, bool(found and found.local_apps)) if not (part or opened or program) and (write or found or path.startswith("/api/")) else None
        if idle_stop:
            idle_stop.mark_seen()
        if not found and not alive:
            self._label = "画面のファイル"
            f = None if write else site.page(path)
            if f is None:
                raise Fail(site.messages["none"], 404)
            kind = site.types.get(f.suffix.lower())
            return File(f, kind, download=None if kind else f.name), self._drain_left > 0
        self._label = found.path if found else "/api/alive"
        length = self._length(write)
        if length > ((found.limit if found else None) or site.max_body):
            raise Fail(site.messages["large"], 413)
        body = _Body(self, length, found.wait if found else None)
        if alive or found.raw:
            keep, self.rfile = self.rfile, body          # app が自分で読む分も、決めた長さまで
            try:
                if alive:
                    idle_stop.handle_alive(self)
                else:
                    found.fn(Request(self, path, rest, body, other))
            finally:
                self.rfile, self._drain_left = keep, body.left
            return None, body.left > 0 or not self._started
        req = Request(self, path, rest, body, other)
        if write and (length or not found.empty):
            want = "application/json" if found.body == "json" else found.body
            if found.check_type and (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != want:
                raise Fail(site.messages["type"], 415)
            if found.body == "json":
                req.json = self._json(body)
                self._drain_left = 0
        out = found.fn(req)
        self._drain_left = body.left
        out = out if isinstance(out, (Reply, File)) else Reply(out)
        if part:
            if not _is_part(out.type):
                raise Fail(site.messages["read"], 403)
            out.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
            if self.headers.get("Origin"):               # フォントと module の JS は、これが無いとブラウザが渡さない
                out.headers.update({"Access-Control-Allow-Origin": "null", "Vary": "Origin"})
        elif opened:
            if not _can_open(out):
                raise Fail(site.messages["read"], 403)
        elif found.sandbox_parts and not marked and _apart(out):
            ask = self.path.partition("?")
            out = Reply(b"", 302, headers={"Location": "%s~%s/%s" % (found.path[:-1], site.mark, quote(rest)) + ask[1] + ask[2]})
        if other is not None:
            out.headers.update({"Access-Control-Allow-Origin": other, "Vary": "Origin"})
        return out, body.left > 0

    def _json(self, body):
        def no(_):
            raise ValueError
        try:
            obj = json.loads(body.read().decode("utf-8"), parse_constant=no)       # NaN などは JSON に無い
        except (ValueError, RecursionError):
            obj = None
        if not isinstance(obj, dict):
            raise Fail(self.site.messages["json"], 400)
        return obj


_MARK = re.compile(r"~([0-9a-f]{32})/")
_PART_DEST = ("image", "style", "script", "font")


def _is_part(kind):
    """画像・CSS・JS・フォントか"""
    kind = (kind or "").split(";")[0].strip().lower()
    return kind.startswith(("image/", "font/")) or kind in ("text/css", "text/javascript", "application/javascript")


def _can_open(reply):
    """隔てたページからのリンクで開いてよい返事か。script の動く種類は、app と別のページになる sandbox が付いているときだけ"""
    kind = (reply.type or "").split(";")[0].strip().lower()
    if isinstance(reply, Reply) and reply.status != 200:         # ほかへ移す返事など
        return False
    if kind in ("text/html", "image/svg+xml"):
        return "allow-same-origin" not in (_sandbox(reply) or ["allow-same-origin"])
    return kind in ("application/pdf", "text/plain") or kind.startswith("image/")


def _sandbox(reply):
    """返事の CSP の sandbox の語（"sandbox" から始まる並び）。無ければ None"""
    csp = next((str(v) for k, v in reply.headers.items() if k.lower() == "content-security-policy"), "")
    return next((w for w in (x.split() for x in csp.lower().split(";")) if w[:1] == ["sandbox"]), None)


def _apart(reply):
    """sandbox の CSP で隔てた返事か"""
    return _sandbox(reply) is not None


def _local_origin(origin):
    """http://127.0.0.1:<口> か http://localhost:<口>（この機械のほかの app の画面）"""
    name, _, port = origin.removeprefix("http://").partition(":") if origin.startswith("http://") else ("", "", "")
    return name in ("127.0.0.1", "localhost") and port.isascii() and port.isdigit()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, addr, handler, app, reuse=False):
        self.app, self._busy, self._lock = app, 0, threading.Lock()
        self.allow_reuse_address = reuse
        super().__init__(addr, handler)

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)         # 標準の server_bind は、機械の名前を引いて待たされることがある
        self.server_name, self.server_port = HOST, self.server_address[1]

    def enter(self):
        with self._lock:
            self._busy += 1

    def leave(self):
        with self._lock:
            self._busy -= 1

    def wait_quiet(self, seconds):
        end = time.monotonic() + seconds
        while self._busy > 0 and time.monotonic() < end:
            time.sleep(0.02)

    def stop(self):
        """beside() で動かした物を終わらせる"""
        self.shutdown()
        self.server_close()

    def handle_error(self, request, client_address):
        e = sys.exc_info()[1]
        if not isinstance(e, (ConnectionError, socket.timeout)):
            logger.error("つながりの処理で誤り: %s", _places(e))


def _narrower(base, narrow):
    """base の CSP の、書いた種類だけを狭い並びに置き換える。どの種類でも、もとで許していない物が 1 つでも増えるなら ValueError"""
    if not isinstance(narrow, dict):
        raise ValueError("csp_narrow は、種類ごとの並びで書く")
    new = dict(base)
    for k, values in narrow.items():
        if k not in CSP and k not in CSP_MORE:
            raise ValueError("CSP に無い決まり：%s" % k)
        if isinstance(values, str) or any(set(v) & set(" ;,\r\n") for v in values) or ("'none'" in values and len(values) > 1):
            raise ValueError("csp_narrow は、1 つずつの並びで書く（'none' は 1 つだけで）：%s" % k)
        new[k] = list(values) or ["'none'"]

    def allowed(rules, k):                               # 書いていない種類は、従う先の並びで決まる
        return set(next(rules[x] for x in (k,) + CSP_NEXT.get(k, ()) + ("default-src",) if x in rules)) - {"'none'"}

    for k in tuple(CSP) + CSP_MORE:
        wide = allowed(new, k) - allowed(base, k)
        if wide:
            raise ValueError("csp_narrow で、もとの CSP より広がる：%s の %s" % (k, " ".join(sorted(wide))))
    return new


class Site:
    def __init__(self, name, version, static, routes, csp=..., port=8000, static_at="/static/", index="index.html", errors=(), max_body=MAX_BODY, types=None,
                 allow_no_origin=False, who=..., on_crash=None, error_body=None, messages=None, home=None, opening="%(app)s を開いています: %(url)s", hidden=False, unknown=False,
                 title=None, inline_style=True, on_refuse=None, csp_narrow=None):
        """static      画面のフォルダ。/ は index、static_at の下がフォルダの中（static_at="/" なら、フォルダがそのまま見える）
        error_body  誤りの返事の形を変える (文, 状態, ほかの欄) → dict。既定 {"error": 文, …}
        messages    断りの文を変える（MESSAGES の鍵）
        home        記録の置き場。置き場の違う同じ名前の app を見分ける（書かなければ、static の 1 つ上と、run の引数で見分ける）
        title       人に見せる名前（起動・もう動いている・入れ替えの行。既定は name）
        opening     起動したときに出す 1 行（%(app)s＝title・%(url)s）"""
        self.name, self.version, self.static, self.port, self.index = name, str(version), Path(static), port, index
        if csp is ...:
            raise ValueError("csp を書く：web.CSP_BANG（「!」が動く形）か、None（送らない）か、足し分")
        if csp is None and csp_narrow is not None:
            raise ValueError("csp_narrow は、csp と一緒に書く（csp=None は CSP を送らない）")
        if not self.static.is_dir():
            raise ValueError("画面のフォルダが無い")
        self.static_at, self.max_body = "/" + static_at.strip("/") + "/" if static_at.strip("/") else "/", max_body
        self.allow_no_origin, self.who, self.on_crash, self.opening = allow_no_origin, by_meta if who is ... else who, on_crash, opening
        self.hidden, self.unknown, self.title, self.on_refuse = hidden, unknown, title or name, on_refuse
        self.error_body = error_body or (lambda message, status, extra: dict({"error": message}, **extra))
        self.errors = errors if isinstance(errors, dict) else {t: None for t in errors}
        self.types = dict(TYPES, **{k.lower(): v for k, v in (types or {}).items()})
        self.messages = dict(MESSAGES, **(messages or {}))
        if "disk" in (messages or {}) and "disk_read" not in messages:
            self.messages["disk_read"] = messages["disk"]                       # disk だけを替えている app の文を、読む頼みにも使う
        self.home, self.parser = home, None
        self.root_id = _mark(home or self.static.parent)
        self.exact, self.under, self.mark = {}, [], secrets.token_hex(16)       # mark は、sandbox_parts の住所に入れる札
        routes = list(routes)
        if not any(r.method == "GET" and r.path == "/api/meta" for r in routes):
            routes.append(meta())
        for r in routes:
            key = (r.method, r.path)
            if key in self.exact or any(key == (x.method, x.path) for x in self.under):
                raise ValueError("同じ受け口が 2 つある：%s %s" % key)
            if r.path.endswith("/*"):
                self.under.append(r)
            else:
                self.exact[key] = r
        self.under.sort(key=lambda r: -len(r.path))
        # Referrer-Policy は same-origin。ほかの場所へは、no-referrer と同じく何も送らない。no-referrer だと、Safari の中身（WebKit）では
        # 自分の画面の navigator.sendBeacon（文字・空）とふつうの form の Origin が null になり、_check_origin に断られる（2026-12-26 に実測）
        self.headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                        "Referrer-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin"}
        if csp is not None:
            self.headers["Content-Security-Policy"] = self._csp(csp, inline_style, csp_narrow)
        methods = {r.method for r in routes} - {"*"}
        self.handler = type("Handler", (_Handler,), dict({"do_" + m: _Handler._handle for m in methods}, site=self))

    @staticmethod
    def _csp(more, inline_style=True, narrow=None):
        out = {k: [x for x in v if inline_style or x != "'unsafe-inline'"] for k, v in CSP.items()}
        for k, values in more.items():
            if k not in CSP and k not in CSP_MORE:
                raise ValueError("CSP に無い決まり：%s" % k)
            if isinstance(values, str) or any(set(v) & set(" ;,\r\n") for v in values):
                raise ValueError("CSP の足し分は、1 つずつの並びで書く：%s" % k)
            out[k] = [v for v in out.get(k, out["default-src"]) if v != "'none'"] + list(values)
        if narrow is not None:
            out = _narrower(out, narrow)
        return "; ".join("%s %s" % (k, " ".join(dict.fromkeys(v))) for k, v in out.items())

    def find(self, method, path):
        r = self.exact.get((method, path)) or self.exact.get(("*", path))
        if r:
            return r, ""
        for r in self.under:
            if r.method in (method, "*") and path.startswith(r.path[:-1]):
                return r, unquote(path[len(r.path) - 1:])
        return None, ""

    def page(self, path):
        if path == "/":
            f = inside(self.static, self.index)
        elif path.startswith(self.static_at) and not path.startswith("/api/"):
            f = inside(self.static, unquote(path[len(self.static_at):]), self.hidden)
        else:
            f = None
        return f if f is not None and (self.unknown or f.suffix.lower() in self.types) else None

    def refuse(self, e, label="断り", method=""):
        """例外を返事にする"""
        for t, make in self.errors.items():
            if isinstance(e, t) and not isinstance(e, Fail):
                e = make(e) if make else Fail(str(e), getattr(e, "status", 400))
                break
        if not isinstance(e, Fail):
            text = "%s で%s: %s" % (label, "読み書きに失敗" if isinstance(e, OSError) else "思わぬ誤り", _places(e))
            if self.on_crash and not isinstance(e, OSError):
                self.on_crash(e, label)
            elif applog and not isinstance(e, OSError):
                applog.write_crash(Crash, Crash(text), None, where=label)
            else:
                logger.error(text)
            e = Fail(self.messages[("disk_read" if method in ("GET", "HEAD") else "disk") if isinstance(e, OSError) else "broken"], 500)
        if self.on_refuse:
            try:
                self.on_refuse(label, method, e.status, e.message)
            except Exception as x:                       # 記録に失敗しても、断りは返す
                logger.error("on_refuse で誤り: %s", _places(x))
        return Reply(self.error_body(e.message, e.status, e.extra), e.status)

    # ---- 起こす ----
    def _identify(self, args, home):
        """見分けの印を決める。home が無ければ、app のフォルダと、既定から変えた引数で"""
        if home or self.home:
            self.root_id = _mark(home or self.home)
            return
        given = {k: _place(v) for k, v in vars(args).items() if k not in ("port", "no_open", "idle_minutes")}
        if self.parser:
            given = {k: v for k, v in given.items() if v != _place(self.parser.get_default(k))}
        self.root_id = _mark(self.static.parent, given)

    def add_arguments(self, parser, port=None):
        self.parser = parser
        parser.add_argument("--port", type=int, default=self.port if port is None else port, help="待ち受ける口（ふさがっていたら次の空き。0 は空きを任せる）")
        parser.add_argument("--no-open", action="store_true", help="ブラウザを開かない")
        if idle_stop:
            idle_stop.add_argument(parser)               # --idle-minutes（既定 10。0 で止めない）

    def server(self, port, app, search=True, avoid=()):
        """サーバーを作る（まだ動かさない）。port がふさがっていたら次の空きを探す（search=False なら探さない）。avoid の口は使わない"""
        last = None
        for p in [0] * (1 + len(avoid)) if port == 0 else _ports(port, search, avoid):
            try:
                httpd = _Server((HOST, p), self.handler, app)
                if httpd.server_port not in avoid:
                    return httpd
                httpd.server_close()                     # 空きを任せたら、避ける口が当たった
                continue
            except OSError as e:
                last = e
            if os.name != "nt" and _free(p):             # 誰もいない（前のつながりの後始末の間だけ）なら、同じ口を取る
                try:
                    return _Server((HOST, p), self.handler, app, reuse=True)
                except OSError as e:
                    last = e
        raise OSError(getattr(last, "errno", None) or errno.EADDRINUSE, "空いている口が見つからない")

    def beside(self, port, app=None):
        """app の本体の横で、別の口で動かす（build の中で呼ぶ）。返す物の url が開く場所、stop() で終わる。
        入れ替えで前の自分がまだ口を持っていたら、離すのを待って同じ口を取る（口が変わると、画面に覚えた物が別になる）"""
        end = time.monotonic() + 6
        while port and time.monotonic() < end and not _free(port) and by_meta(self, port):
            time.sleep(0.1)
        httpd = self.server(port, app)
        httpd.url = "http://%s:%d/" % (HOST, httpd.server_address[1])
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        return httpd

    def running(self, port, search=True, avoid=()):
        """port から順に、もう動いているこの app を who で探す。（口, who の返した物）か None"""
        for p in _ports(port, search, avoid) if port and self.who else ():
            if _free(p):
                return None
            found = self.who(self, p)
            if found:
                return p, found
        return None

    def _open(self, url, page, port, app):
        """ブラウザで開く。page の返した道筋は、券が入ることがあるので、どこにも書かない。終了コードを返す"""
        if page:
            try:
                path = page(port, app)
                if not _path_ok(path):
                    raise ValueError("page の返した物が、/ で始まる道筋でない")
            except Exception as e:
                logger.error("開く住所を作れませんでした: %s", _places(e))
                print("画面を開けませんでした。もう一度起動してください。", file=sys.stderr, flush=True)
                return 1
            url = url[:-1] + path
        webbrowser.open(url)
        return 0

    def run(self, args, build, on_close=None, busy=None, started=None, home=None, search=True, avoid=(), page=None, on_stopping=None):
        """起動から終わりまで。終了コードを返す
        build()           app の中身を作って返す（req.app になる）。もう動いているときは呼ばない
        on_close(app)     終わるときの片付け（途中の頼みを待ったあと）
        on_stopping(app)  止まり始めたとき（途中の頼みを待つ前）に、1 回だけ
        busy(app)         True の間は、画面が閉じていても idle_stop で止めない
        started(app, 口)  待ち受けを始める直前（記録など）
        home              記録の置き場（もう動いている自分の見分け）
        search=False      次の口を探さない。avoid=(口, …) その口では開かない
        page(口, app)     開く道筋（"/open?t=…"）を返す。もう動いている自分を開くときは、app は None"""
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")             # Windows のターミナルでも字が化けないように
            except (AttributeError, ValueError):
                pass
        how = dict({} if search else {"search": False}, **({"avoid": tuple(avoid)} if avoid else {}))    # 書いたときだけ渡す（server を上書きしている app のため）
        self._identify(args, home)
        signals = _catch_signals()
        app = httpd = None
        built = False
        try:
            port, now = args.port, self.running(args.port, **how)
            if now and now[1].get("version") == self.version:
                url = "http://%s:%d/" % (HOST, now[0])
                logger.info("同じ版がもう動いているので、それを開く port=%d", now[0])
                print("%s はもう動いています: %s" % (self.title, url), flush=True)
                return 0 if args.no_open else self._open(url, page, now[0], None)
            if now and take_over(now[1], now[0]):
                logger.info("前の版（%s）を終わらせて、入れ替わった", now[1].get("version"))
                print("前に動いていた %s（%s）を終わらせて、新しく起動します。" % (self.title, now[1].get("version")), flush=True)
            app, built = build(), True
            try:
                httpd = self.server(port, app, **how)
            except (OSError, OverflowError) as e:
                logger.error("起動できませんでした: %s", _places(e))
                print("起動できませんでした。ほかの app が口（ポート）を使っています。", file=sys.stderr, flush=True)
                return 1
            port = httpd.server_address[1]
            if started:
                started(app, port)
            url = "http://%s:%d/" % (HOST, port)
            print(self.opening % {"app": self.title, "url": url}, flush=True)       # start.command は、この 1 行の http://… を読む
            if not args.no_open:
                t = threading.Timer(0.4, self._open, args=(url, page, port, app))
                t.daemon = True
                t.start()
            minutes = getattr(args, "idle_minutes", 0)
            if idle_stop:
                if busy and minutes > 0:
                    threading.Thread(target=_stay, args=(busy, app), daemon=True).start()
                idle_stop.start(httpd, minutes)
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            for s in signals:
                signal.signal(s, signal.SIG_IGN)         # 片付けの途中で、もう一度の合図に止められない
            if on_stopping and built:
                try:
                    on_stopping(app)
                except BaseException as e:               # sys.exit() でも、終わる手順は続ける
                    logger.error("止まり始めの関数で誤り: %s", _places(e))
            if httpd:
                httpd.server_close()
                httpd.wait_quiet(CLOSE_WAIT)
            if on_close and built:
                on_close(app)
            logger.info("終了")
            if applog:
                applog.close()
        return 0


def _path_ok(path):
    """自分の口の中の道筋か（/ で始まり、住所に書ける字だけ）"""
    return isinstance(path, str) and re.fullmatch(r"/[!-~]*", path) is not None and "\\" not in path


def _ports(port, search, avoid):
    return [p for p in (range(port, min(port + PORT_TRIES, 65536)) if search else (port,)) if p not in avoid]


def _place(v):
    """引数の値を、比べる字にする。場所かもしれない字は、今いるフォルダからの道筋にそろえる"""
    if isinstance(v, (list, tuple)):
        return [_place(x) for x in v]
    return str(Path(v).expanduser().resolve()) if isinstance(v, (str, Path)) and str(v) else repr(v)


def _mark(home, given=None):
    """置き場の印（置き場そのものは、外に出さない）"""
    text = _place(home) + (json.dumps(given, sort_keys=True, ensure_ascii=False) if given else "")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _stay(busy, app):
    while True:
        if busy(app):
            idle_stop.mark_seen()
        time.sleep(2)


def _free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((HOST, port)) != 0


def by_meta(site, port, path="/api/meta"):
    """who の既定：path の返事の名前が同じで、置き場も同じ（前からの版には印が無いので、名前だけで見る）なら、その中身"""
    found = _meta(port, path)
    return found if found and found.get("app") == site.name and found["root"] in (None, site.root_id) else None


def _meta(port, path, timeout=1.5):
    """path の JSON（root は置き場の印）。プロキシの設定は使わない"""
    c = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        c.request("GET", path)
        r = c.getresponse()
        meta = json.loads(r.read(65536).decode("utf-8")) if r.status == 200 else None
        return dict(meta, root=r.getheader("X-App-Root")) if isinstance(meta, dict) else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        c.close()


def take_over(meta, port, wait=6.0):
    """前の版を終わらせて、口が空くのを待つ。空いたら True"""
    pid = meta.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1 or pid == os.getpid():     # 0 と負の数は、まとまり全体への合図になる
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if _free(port):
            return True
        time.sleep(0.1)
    return False


def _catch_signals():
    """終わりの合図を、Ctrl+C と同じ終わり方にする"""
    def stop(*_):
        raise KeyboardInterrupt
    if threading.current_thread() is not threading.main_thread():
        return []
    out = []
    for name in ("SIGTERM", "SIGINT", "SIGBREAK", "SIGHUP"):
        s = getattr(signal, name, None)
        if s is not None and signal.getsignal(s) != signal.SIG_IGN:                 # nohup で起こしたときは、SIGHUP を無視したまま
            signal.signal(s, stop)
            out.append(s)
    return out
