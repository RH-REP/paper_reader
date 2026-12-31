# 画面を閉じたらサーバーを自分で止める見張り（idle_stop）。標準の http.server 用。Mac・Windows のどちらでも動く。
# 正本は shared_modules/modules/idle_stop/idle_stop.py。各 app はこのファイルをそのまま写して使う（直すときは正本を直して写し直す）。
#
# 何をするか:
#   画面（同じ部品の alive.js）が 30 秒ごとに POST …/api/alive を送る。サーバーはどの要求でも時刻を覚え、
#   決めた時間（既定 10 分）何も来なければ自分で止まる。画面を閉じて放っておくと、裏のプログラムも止まる。
#   時計は start() のときから数えるので、画面が 1 度も開かれなくても止まる。
#
# 使い方（自作のサーバー）:
#   import idle_stop
#   idle_stop.add_argument(parser)                       # --idle-minutes（既定 10。0 で止めない）
#   server = ThreadingHTTPServer(addr, idle_stop.wrap(MyHandler))
#   idle_stop.start(server, args.idle_minutes)           # serve_forever() の直前に呼ぶ
#   server.serve_forever()                               # 止まるときはここから戻る（いつもの後始末を通る）
#
#   wrap() を使わないとき: do_GET・do_POST・do_HEAD の頭で idle_stop.mark_seen() を呼び、
#   do_POST の頭で `if idle_stop.handle_alive(self): return` を書く。
#
# 使い方（置いてあるファイルを配るだけのサーバー。python -m http.server の代わり）:
#   python idle_stop.py 8000 --bind 127.0.0.1 --directory dist [--idle-minutes 10]
from __future__ import annotations

import argparse
import json
import sys
import threading
import time

DEFAULT_MINUTES = 10.0

_last_seen = time.monotonic()
_minutes = 0.0


def mark_seen() -> None:
    """要求が来た時刻を覚える。"""
    global _last_seen
    _last_seen = time.monotonic()


def idle_seconds() -> float:
    return time.monotonic() - _last_seen


def add_argument(parser: argparse.ArgumentParser, default: float = DEFAULT_MINUTES) -> None:
    parser.add_argument(
        "--idle-minutes",
        type=float,
        default=default,
        help="stop by itself after this many minutes without any request from the page (0 disables; default %(default)s)",
    )


def is_alive_path(path: str) -> bool:
    """…/api/alive か（問い合わせの文字は見ない。画面の置き場が /web/ などでも受ける）。"""
    return path.split("?", 1)[0].split("#", 1)[0].rstrip("/").endswith("/api/alive")


def handle_alive(handler) -> bool:
    """POST …/api/alive なら答えて True を返す。ほかは何もせず False。do_POST の頭で呼ぶ。"""
    if not is_alive_path(handler.path):
        return False
    mark_seen()
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length > 0:
        handler.rfile.read(length)
    body = json.dumps({"ok": True, "idle_minutes": _minutes}).encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)
    return True


def wrap(handler_cls):
    """どの要求でも時刻を覚え、POST …/api/alive に答えるハンドラーの子クラスを返す。"""

    class IdleStopHandler(handler_cls):
        def do_HEAD(self):
            mark_seen()
            return self._parent("do_HEAD")

        def do_GET(self):
            mark_seen()
            return self._parent("do_GET")

        def do_POST(self):
            mark_seen()
            if handle_alive(self):
                return None
            return self._parent("do_POST")

        def _parent(self, name):
            """元のハンドラーに渡す。受け口が無ければ、標準の部品と同じ 501"""
            method = getattr(handler_cls, name, None)
            if method is None:
                self.send_error(501, "Unsupported method (%r)" % name[3:])
                return None
            return method(self)

    for name in ("do_PUT", "do_DELETE", "do_PATCH", "do_OPTIONS"):
        original = getattr(handler_cls, name, None)
        if original is not None:
            def method(self, _original=original):
                mark_seen()
                return _original(self)
            setattr(IdleStopHandler, name, method)
    IdleStopHandler.__name__ = handler_cls.__name__
    return IdleStopHandler


def start(server, idle_minutes: float = DEFAULT_MINUTES, on_stop=None) -> bool:
    """見張りを始める。idle_minutes が 0 以下なら何もしない（False を返す）。

    時間が過ぎたら 1 行出して on_stop() を呼ぶ。on_stop が無ければ server.shutdown()
    （serve_forever() が戻る）。serve_forever() を使わないサーバーは on_stop に止め方を渡す。
    """
    global _minutes
    _minutes = max(0.0, float(idle_minutes or 0.0))
    mark_seen()
    if _minutes <= 0:
        return False
    limit = _minutes * 60.0
    interval = max(0.2, min(5.0, limit / 4.0))
    stop = on_stop if on_stop is not None else server.shutdown

    def watch() -> None:
        while True:
            time.sleep(interval)
            if idle_seconds() > limit:
                print(f"Idle for {_minutes:g} min with no page open; stopping.", flush=True)
                stop()
                return

    threading.Thread(target=watch, name="idle-stop", daemon=True).start()
    return True


def main(argv=None) -> int:
    """python -m http.server の代わり：フォルダを配り、画面が閉じたら自分で止まる。"""
    import functools
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    parser = argparse.ArgumentParser(description="Static file server that stops by itself when no page is open.")
    parser.add_argument("port", type=int, nargs="?", default=8000)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--directory", default=".")
    add_argument(parser)
    args = parser.parse_args(argv)
    handler = functools.partial(wrap(SimpleHTTPRequestHandler), directory=args.directory)
    server = ThreadingHTTPServer((args.bind, args.port), handler)
    print(f"Serving {args.directory} at http://{args.bind}:{args.port}/", flush=True)
    start(server, args.idle_minutes)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
