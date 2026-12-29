# applog.py - shared part "applog" of shared_modules（log/ の記録。正本は shared_modules/modules/applog/applog.py）
# 起動・終了・環境・エラーの全文を log/ に残す。題材の字・訳・質問・答えは書かない（操作の名前・印・数だけ）。
# 標準ライブラリだけ。Python 3.9 以上。Mac・Windows・Linux。app の側で直さない（app に固有の物は configure() か、app の側のファイルで渡す）。
# 出どころ：recall_cards・stage_camera_scan・paper_reader の applog.py（2026-12-20 に部品にし、2026-12-29 に 3 つの形をまとめた）。
#
# 書き方は 3 つ。app は 1 つを選ぶ。どれも README.txt と crash/<日時>_<部分>/report.md を書き、古い物を件数で消す。
#   1. app.log に続けて書く（画面のある app の既定）
#        applog.configure("app の名前", README の字)          # setup() の前に呼ぶ
#        applog.setup(log_dir)                                # log/app.log（512 KB で app.log.1〜3 へ回す）
#        applog.log_environment(版, 口, 前からあるか, 欄=値)・applog.log_counts(papers=3)・applog.logger.info(…)
#        applog.write_crash(*sys.exc_info(), where="ask")・applog.close()
#   2. 起動ごと・場面ごとに 1 ファイル（装置の app・1 回ずつ動かす道具）
#        applog.configure("app の名前", README の字, logger_name=…, settings_files=["config/camera.json"])
#        session = applog.start("scan", root=tk の窓)          # log/scan/<日時>_<pid>.log。logging の全部の記録が入る
#        session.crash("何が起きたか", sys.exc_info())・session.close(終了コード)
#   3. 呼べば 1 行書く物（log("…")）。続けて書く file= か、起動ごとの run_dir= を選ぶ
#        log = applog.AppLog(log_dir, file="server.log")・log.start_info(argv, 設定)・log.install_hooks()・log.crash(部分, 字)
#
# log/ を 1 つの zip にまとめる（送信はしない。元の log/ は書き換えない）:
#   b = applog.bundle(log_dir)          # b.data＝zip の中身、b.name＝名前の案、b.summary()＝中のファイルの名前・大きさ・期間、外した物、伏せた数
#   決まりと、伏せる物・伏せられない物は、下の「まとめ」の節の頭
from __future__ import annotations

import faulthandler
import io
import json
import logging
import os
import platform
import re
import shutil
import socket
import stat
import sys
import threading
import time
import traceback
import unicodedata
import zipfile
import zlib
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import quote

logger = logging.getLogger("applog")
logger.addHandler(logging.NullHandler())   # setup() の前（試験など）は、どこにも出さない
log = logger                               # 書き方 2 の記録の名前（configure で app の名前になる）

LOG_BYTES = 512 * 1024      # 書き方 1
LOG_FILES = 3
CRASH_KEEP = 20             # 書き方 1・3 で残すレポートの数
KEEP_LOGS = 50              # 書き方 2 で、場面ごとに残す記録の数
KEEP_CRASHES = 30           # 書き方 2 で残すレポートの数
TAIL_LINES = 300            # レポートに写す記録の末尾の行数

HERE = Path(__file__).resolve().parent
APP_DIR = HERE              # app の一番上（コミット・設定の写しの元）
LOG_DIR = HERE / "log"      # 書き方 2 の既定の置き場
SETTINGS_FILES = []         # 書き方 2 で、記録とレポートに写す設定（APP_DIR から。合言葉の入ったファイルは書かない）
LOG_ARGV = True             # 書き方 2 で、起動の引数と作業フォルダを書くか（引数にファイルの名前が来る app は False）

_log_dir = None

APP_NAME = "app"
README_TEXT = """log フォルダ

このフォルダには、app の動作の記録だけが入ります。
不具合や改善の相談をするときは、このフォルダをそのまま渡してください。

  app.log            起動・終了・環境・操作の名前と数・エラーの全文（古い分は app.log.1 〜 app.log.%d）
  server.log         start.command で起動したときの、サーバーの出力
  crash/<日時>_server/report.md   止まったときの報告（新しい %d 件まで）
""" % (LOG_FILES, CRASH_KEEP)


def configure(app_name=None, readme_text=None, logger_name=None, app_dir=None, log_dir=None,
              settings_files=None, log_argv=None):
    """app に固有の物を渡す。記録を始める前（setup()・set_dir()・start() の前）に呼ぶ。渡さなかった物は変えない。
    readme_text の中の {keep}・{crashes} は、書き方 2 では残す数になる。
    app_dir を渡すと、log_dir の既定はその下の log/ になる"""
    global APP_NAME, README_TEXT, APP_DIR, LOG_DIR, SETTINGS_FILES, LOG_ARGV, log
    if app_name:
        APP_NAME = str(app_name)
        log = logging.getLogger(APP_NAME)
    if logger_name:
        log = logging.getLogger(logger_name)
    if readme_text:
        README_TEXT = str(readme_text)
    if app_dir:
        APP_DIR = Path(app_dir)
        LOG_DIR = APP_DIR / "log"
    if log_dir:
        LOG_DIR = Path(log_dir)
    if settings_files is not None:
        SETTINGS_FILES = list(settings_files)
    if log_argv is not None:
        LOG_ARGV = bool(log_argv)


# ================================================================ 共通の道具

def app_commit(app_dir=None):
    """app のコミットの頭 7 桁（どの版で起きたか）。git を呼ばずにファイルから読む。分からなければ空"""
    git = Path(app_dir or APP_DIR) / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head[:7]
        ref = head[5:]
        if (git / ref).exists():
            return (git / ref).read_text(encoding="utf-8").strip()[:7]
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split()[0][:7]
    except OSError:
        pass
    return ""


def _user():
    return os.environ.get("USER") or os.environ.get("USERNAME") or Path.home().name


def _home_re():
    home = str(Path.home())
    return re.compile(re.escape(home) + r"(?![A-Za-z0-9_-])") if len(home) > 1 else None


def _user_re():
    user = _user()
    if len(user) < 2 or user == "root":
        return None
    return re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(user))


def hide_home(text):
    """道筋の中のホームのフォルダ（ユーザー名を含む）を ~ にする"""
    rx = _home_re()
    return rx.sub("~", str(text)) if rx else str(text)


def scrub(text, data_root=None):
    """記録や外に出す文から、この機械の場所を伏せる（データの置き場 → <data>、ホーム → ~、ユーザー名 → <user>）"""
    text = str(text)
    if data_root:
        text = text.replace(str(data_root), "<data>")
    text = hide_home(text)
    rx = _user_re()
    return rx.sub("<user>", text) if rx else text


def _stamp(when=None):
    return (when or datetime.now()).strftime("%Y%m%d_%H%M%S")


def _write_atomic(path, text):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _rotate(path, max_bytes, backups):
    """path が大きくなっていたら、path.1 … path.N へ回す"""
    try:
        if path.stat().st_size < max_bytes:
            return
    except FileNotFoundError:
        return
    for i in range(backups, 0, -1):
        src = path.with_name("%s.%d" % (path.name, i - 1)) if i > 1 else path
        if src.exists():
            os.replace(src, path.with_name("%s.%d" % (path.name, i)))


def prune(folder, pattern, keep, dirs=False, spare=None):
    """名前の順で新しい keep 件を残して消す（spare は数に入れて、消さない）"""
    try:
        items = sorted(p for p in Path(folder).glob(pattern) if p.is_dir() == dirs and p != spare)
    except OSError:
        return
    keep -= spare is not None
    for p in items[:-keep] if keep else items:
        try:
            shutil.rmtree(p) if dirs else p.unlink()
        except OSError:
            pass


def _tail(path, lines):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    except OSError:
        return []


def _report(log_dir, part, title, facts, sections, keep, when=None):
    """crash/<日時>_<部分>/report.md を書き、古い物を件数で消す。sections は (見出し, 字)。書いたフォルダを返す"""
    base = Path(log_dir) / "crash"
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(part))[:40] or "app"
    stem = "%s_%s" % (_stamp(when), safe)
    folder, n = base / stem, 1
    while folder.exists():
        n += 1
        folder = base / ("%s_%d" % (stem, n))
    folder.mkdir(parents=True)
    lines = ["# %s" % title, "", "- 日時: %s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S")]
    lines += ["- %s: %s" % kv for kv in facts]
    for head, text in sections:
        lines += ["", "## %s" % head, "", "```", str(text).rstrip() or "（無し）", "```"]
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    prune(base, "*", keep, dirs=True, spare=folder)         # 同じ秒に続けて止まっても、今書いた物は残す
    return folder


# ================================================================ 書き方 1：app.log に続けて書く

def setup(log_dir, console=True):
    """log/ を用意し、README.txt を書き、記録を始める"""
    global _log_dir
    _log_dir = Path(log_dir)
    _log_dir.mkdir(parents=True, exist_ok=True)
    (_log_dir / "README.txt").write_text(README_TEXT, encoding="utf-8")
    logger.setLevel(logging.INFO)
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = RotatingFileHandler(_log_dir / "app.log", maxBytes=LOG_BYTES, backupCount=LOG_FILES, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    if console:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    logger.propagate = False
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook
    return logger


def close():
    """app.log を閉じる（書き方 3 では、1 行ごとに閉じているのですることが無い）"""
    for h in list(logger.handlers):
        if isinstance(h, _ToCurrent):
            continue
        logger.removeHandler(h)
        h.close()


def log_environment(version, port, data_dir_exists=None, **more):
    """起動の 1 行。app だけの欄は名前を付けて足す（本文・場所は渡さない）"""
    fields = [("version", version), ("python", platform.python_version()), ("os", platform.platform()),
              ("machine", platform.machine()), ("port", port)]
    if data_dir_exists is not None:
        fields.append(("data", "あり" if data_dir_exists else "新規"))
    fields += list(more.items())
    fields.append(("commit", app_commit() or "不明"))
    logger.info("起動 %s", " ".join("%s=%s" % kv for kv in fields))


def log_counts(**counts):
    """数だけを書く（本文は書かない）。例 log_counts(papers=3)"""
    logger.info("数 %s", " ".join("%s=%d" % (k, v) for k, v in counts.items()))


def set_dir(log_dir):
    """記録の置き場だけを決める（app.log は開かない）"""
    global _log_dir
    _log_dir = Path(log_dir)
    _log_dir.mkdir(parents=True, exist_ok=True)
    readme = _log_dir / "README.txt"
    if not readme.exists():
        readme.write_text(README_TEXT, encoding="utf-8")


def write_crash(exc_type, exc, tb, where="server"):
    """log/crash/<日時>_server/report.md を書き、古いものを件数で消す。書いた場所を返す"""
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    if _current:
        return _current.crash(where, text)
    logger.error("止まりました（%s）\n%s", where, text)
    if _log_dir is None:
        return None
    try:
        return _report(_log_dir, "server", "%s が止まったときの報告" % APP_NAME,
                       [("場所", where), ("app のコミット", app_commit() or "不明"),
                        ("Python", platform.python_version()), ("OS", platform.platform())],
                       [("エラーの全文", text)], CRASH_KEEP)
    except OSError:
        logger.exception("止まったときの報告を書けませんでした")
        return None


def _excepthook(exc_type, exc, tb):
    if issubclass(exc_type, KeyboardInterrupt):
        return
    write_crash(exc_type, exc, tb, "main")


def _thread_excepthook(args):
    if args.exc_type is SystemExit:
        return
    write_crash(args.exc_type, args.exc_value, args.exc_traceback, "thread")


# ================================================================ 書き方 2：起動ごと・場面ごとに 1 ファイル

def environment():
    """動かした環境。ホームのフォルダは ~ にする"""
    env = {"python": sys.version.split()[0], "executable": hide_home(sys.executable), "platform": platform.platform(),
           "machine": platform.machine()}
    if LOG_ARGV:
        env.update(argv=[hide_home(a) for a in sys.argv], cwd=hide_home(os.getcwd()))
    env.update(pid=os.getpid(), commit=app_commit())
    return env


class Session:
    """1 つの場面の 1 回の起動の記録。start() で作る"""

    def __init__(self, screen, log_dir=None, app_dir=None):
        self.screen = screen
        self.log_dir = Path(log_dir or LOG_DIR)
        self.app_dir = Path(app_dir or APP_DIR)
        self.dir = self.log_dir / screen
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / ("%s_%d.log" % (_stamp(), os.getpid()))
        self.handler = logging.FileHandler(self.path, encoding="utf-8")
        self.handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))

    def open(self):
        global _log_dir
        _log_dir = self.log_dir
        root = logging.getLogger()
        root.addHandler(self.handler)
        if root.level == logging.NOTSET or root.level > logging.INFO:
            root.setLevel(logging.INFO)
        self.write_readme()
        prune(self.dir, "*.log", KEEP_LOGS)
        prune(self.dir, "*.stderr.txt", KEEP_LOGS)      # 親が向けた、子の画面の端末出力
        prune(self.log_dir / "crash", "*", KEEP_CRASHES, dirs=True)
        log.info("起動 %s %s", self.screen, json.dumps(environment(), ensure_ascii=False))
        for name, text in self.settings_texts().items():
            log.info("設定 %s: %s", name, " ".join(text.split()))
        # Python ごと落ちる不具合（セグメンテーション違反など）でも、どこで落ちたかを記録に書く
        try:
            faulthandler.enable(file=self.handler.stream, all_threads=True)
        except (ValueError, OSError, AttributeError):
            pass
        self._prev_hooks = (sys.excepthook, threading.excepthook)
        sys.excepthook = self._on_exception
        threading.excepthook = self._on_thread_exception
        return self

    def close(self, code=0):
        log.info("終了 %s（終了コード %s）", self.screen, code)
        try:
            faulthandler.disable()
        except Exception:  # noqa: BLE001
            pass
        sys.excepthook, threading.excepthook = self._prev_hooks
        logging.getLogger().removeHandler(self.handler)
        self.handler.close()

    def write_readme(self):
        text = README_TEXT.replace("{keep}", str(KEEP_LOGS)).replace("{crashes}", str(KEEP_CRASHES))
        try:
            (self.log_dir / "README.txt").write_text(text, encoding="utf-8")
        except OSError:
            pass

    def _on_exception(self, etype, value, tb):
        self.crash("落ちた（捕まえていない例外）", (etype, value, tb))
        self._prev_hooks[0](etype, value, tb)

    def _on_thread_exception(self, args):
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread else "?"
        self.crash("スレッド %s が例外で止まった" % name, (args.exc_type, args.exc_value, args.exc_traceback))
        self._prev_hooks[1](args)

    def install_tk(self, root):
        """画面の処理（ボタン・after）で起きた例外も記録する。tkinter は端末に出して続けるだけなので"""
        def report(etype, value, tb):
            self.crash("画面の処理で例外", (etype, value, tb))
            traceback.print_exception(etype, value, tb)
        root.report_callback_exception = report

    def crash(self, what, exc_info=None, detail=""):
        """crash/<日時>_<場面>/ にレポートを書き、その場所を返す。レポートが書けなくても例外は出さない"""
        text = "".join(traceback.format_exception(*exc_info)) if exc_info else ""
        log.error("%s\n%s%s", what, text, detail)
        try:
            self.handler.flush()
            return write_report(self.screen, what, text + detail, self.path, self.log_dir, self.app_dir)
        except Exception:  # noqa: BLE001  記録のせいで落とさない
            return None

    def settings_texts(self):
        out = {}
        for name in SETTINGS_FILES:
            try:
                out[name] = (self.app_dir / name).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
        return out


def write_report(screen, what, text, log_path=None, log_dir=None, app_dir=None, when=None):
    """crash/<日時>_<場面>/ に report.md・設定の写し（settings/）・記録の末尾（log_tail.txt）を書く"""
    log_dir, app_dir = Path(log_dir or LOG_DIR), Path(app_dir or APP_DIR)
    env = environment()
    facts = [("app のコミット", env["commit"] or "不明"), ("Python", "%s（%s）" % (env["python"], env["executable"])),
             ("環境", env["platform"])]
    if "argv" in env:
        facts.append(("起動の引数", " ".join(env["argv"])))
    facts.append(("記録", Path(log_path).relative_to(log_dir) if log_path else "なし"))
    folder = _report(log_dir, screen, "%s: %s" % (screen, what), facts, [("エラーの全文", text)], KEEP_CRASHES, when)
    for name in SETTINGS_FILES:
        if (app_dir / name).is_file():
            dst = folder / "settings" / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(app_dir / name, dst)
    if log_path and Path(log_path).is_file():
        (folder / "log_tail.txt").write_text("\n".join(_tail(log_path, TAIL_LINES)) + "\n", encoding="utf-8")
    return folder


def start(screen, root=None, **kw):
    """記録を始める。root（tkinter の窓）を渡すと、画面の処理の例外も記録する"""
    session = Session(screen, **kw).open()
    if root is not None:
        session.install_tk(root)
    return session


# ================================================================ 書き方 3：呼べば 1 行書く

_current = None     # フックを入れた AppLog。logger と write_crash（web_server.py が使う口）の書き先になる


class _ToCurrent(logging.Handler):
    def emit(self, record):
        if _current:
            _current(record.getMessage())


class _To(logging.Handler):
    def __init__(self, target):
        super().__init__(logging.INFO)
        self.target = target

    def emit(self, record):
        self.target(record.getMessage())


class AppLog:
    """出来事を端末と log/ の両方に書く。log("…") で 1 行。
    file="server.log"     1 つのファイルに続けて書き、max_bytes で .1〜.backups へ回す（既定）
    run_dir="server"      起動ごとに log/server/<日時>_<pid>.log を作り、新しい keep_runs 個を残す
    app だけの物は継承で足す：version()（版の字）、crash_sections()（レポートに足す節）、
    full_in_log = True（例外の全文を記録の本体にも書く。既定は最後の 1 行だけで、全文はレポートにある。
    記録の末尾を外に出す app で、出る中身を増やさないため）"""

    full_in_log = False

    def __init__(self, log_dir, echo=True, file="server.log", max_bytes=2_000_000, backups=3,
                 run_dir=None, keep_runs=30, keep_crashes=CRASH_KEEP, stream=None):
        self.dir = Path(log_dir).expanduser().resolve()
        (self.dir / "crash").mkdir(parents=True, exist_ok=True)
        self.max_bytes, self.backups, self.keep_crashes = max_bytes, backups, keep_crashes
        self.run_dir = run_dir
        if run_dir:
            (self.dir / run_dir).mkdir(exist_ok=True)
            self.file = self.dir / run_dir / ("%s_%d.log" % (_stamp(), os.getpid()))
            prune(self.dir / run_dir, "*.log", keep_runs)
        else:
            self.file = self.dir / file
        self.echo, self.stream = echo, stream       # stream が None なら、書くときの sys.stderr
        self.lock = threading.Lock()
        self._fh_fault = None
        _write_atomic(self.dir / "README.txt", README_TEXT)

    def __call__(self, msg):
        line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
        if self.echo:
            print(line, file=self.stream or sys.stderr, flush=True)
        with self.lock:
            try:
                if not self.run_dir:
                    _rotate(self.file, self.max_bytes, self.backups)
                with open(self.file, "a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except OSError as e:                    # 記録が書けなくても app は止めない（端末には出る）
                if self.echo:
                    print("log/ に書けない: %s" % e, file=sys.stderr, flush=True)

    def version(self):
        return app_commit() or "不明"

    def crash_sections(self):
        return []

    def start_info(self, argv, settings=None, version=None):
        self("==== 起動 ====")
        self("版: %s  Python: %s  OS: %s" % (" コミット: ".join(x for x in (version, self.version()) if x),
                                           sys.version.split()[0], platform.platform()))
        self(scrub("実行ファイル: %s  引数: %s  pid: %d" % (sys.executable, " ".join(argv), os.getpid())))
        if settings:
            self(scrub("設定: " + ", ".join("%s=%s" % kv for kv in settings.items())))

    def tail(self, lines=80):
        """記録の末尾"""
        return "".join(x + "\n" for x in _tail(self.file, lines))

    def take(self, other):
        """ほかの logger（web_server.py の web.logger など）の INFO より上も、ここに書く"""
        other.addHandler(_To(self))
        other.setLevel(logging.INFO)

    def install_hooks(self):
        """落ちたときにレポートを書く（前のフックは呼び続ける）。logger と write_crash の書き先も自分にする"""
        global _current
        if self._fh_fault is not None:
            return
        _current = self
        if not any(isinstance(h, _ToCurrent) for h in logger.handlers):
            logger.addHandler(_ToCurrent())
            logger.setLevel(logging.INFO)
            logger.propagate = False
        prev_sys, prev_thr = sys.excepthook, threading.excepthook

        def on_sys(tp, val, tb):
            if not issubclass(tp, KeyboardInterrupt):
                self.crash("main", "".join(traceback.format_exception(tp, val, tb)))
            prev_sys(tp, val, tb)

        def on_thread(args):
            if args.exc_type is not SystemExit:
                name = args.thread.name if args.thread else "thread"
                self.crash(name, "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
            prev_thr(args)

        sys.excepthook, threading.excepthook = on_sys, on_thread
        self._fh_fault = open(self.dir / "faulthandler.log", "a", encoding="utf-8")
        faulthandler.enable(file=self._fh_fault, all_threads=True)

    def crash(self, part, tb_text, settings=None):
        """例外の全文を記録と crash/<日時>_<部分>/report.md に書く。書いた場所を返す"""
        tb_text = scrub(tb_text)
        tail = self.tail(100)
        self("例外（%s）: %s" % (part, tb_text.strip().splitlines()[-1] if tb_text.strip() else ""))
        if self.full_in_log and tb_text.strip():
            self(tb_text.rstrip())
        sections = [("エラーの全文", tb_text)]
        if settings:
            sections.append(("設定", scrub("\n".join("%s: %s" % kv for kv in settings.items()))))
        sections += list(self.crash_sections())
        sections.append(("%s の末尾（100 行）" % self.file.name, tail))
        try:
            return _report(self.dir, part, "例外で止まった: %s" % part,
                           [("app のコミット", self.version()), ("Python", platform.python_version()),
                            ("OS", platform.platform()), ("pid", os.getpid())], sections, self.keep_crashes)
        except OSError as e:
            self("レポートを書けない: %s" % type(e).__name__)
            return None

    def close(self):
        """faulthandler.log を閉じる"""
        if self._fh_fault is not None:
            try:
                faulthandler.disable()
                self._fh_fault.close()
            except Exception:  # noqa: BLE001
                pass
            self._fh_fault = None


# ================================================================ まとめ：log/ を 1 つの zip にする
#
# b = bundle(log_dir)                    log_dir を省くと、記録を始めた場所
#     bundle(…, out="場所.zip")           ファイルにも書く（log/ の中には書けない）
#     bundle(…, secrets=[今の合言葉])     app が知っている秘密を、その字のまま伏せる（形で見分けられない短い物は、必ずこれで渡す）
#     bundle(…, paths={"<data>": 場所})   app の外にあるデータの置き場を、その名前に置き換える（app の場所は <app>、ホームは ~ になる）
#
# 入れる物：字のファイルだけ（TEXT_SUFFIXES と、回した .log.1 など）。リンク・ほかの場所とつながったファイル・字でない物・
#   名前が鍵らしい物・伏せ終わらない物は外し、外したわけを zip の中の MANIFEST.txt と戻り値に書く。
# 大きさ：1 ファイルは末尾の MAX_FILE_BYTES まで。zip が max_bytes を超えるなら、古い（更新が前の）ファイルから外す。
# 伏せる物：鍵・パスワード・トークン・cookie らしい名前の後ろの値、よくある鍵の形、秘密鍵の本文、URL の中の合言葉、でたらめに見える長い字、
#   ホーム・app の場所・ユーザー名・この機械の名前。
# 見分けられない物：名前の付いていない短い合言葉、名前の付いていない 16 進の鍵（コミットや sha256 と区別できない）、文に書かれた秘密。
#   app の中のデータ（題名・本文）は伏せない。

TEXT_SUFFIXES = {".log", ".txt", ".md", ".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".out", ".err",
                 ".toml", ".yaml", ".yml", ".ini"}
MAX_ZIP_BYTES = 8_000_000
MAX_FILE_BYTES = 4_000_000
MAX_TEXT_BYTES = 24_000_000     # 伏せる前後の字の合計（縮みやすい記録で、いつまでも終わらないのを防ぐ）
MAX_FILES = 500
MASK = "<伏せた>"

_KW = (r"pass(?:word|wd|phrase|code)|pwd|secret(?!ar)|token|api[_-]?key|access[_-]?key|private[_-]?key|signing[_-]?key|"
       r"encrypt(?:ion)?[_-]?key|auth[_-]?key|secret[_-]?key|credential|authorization|cookie|session[_-]?(?:id|key)|csrf|xsrf|jwt|"
       r"(?<![A-Za-z])(?:pass|pw|auth)(?![A-Za-z])|合言葉|パスワード|パスコード|パスフレーズ|暗証番号|秘密の?鍵|トークン|クッキー")
_Q = r"\\*[\"']"
_KEY_RE = re.compile(r"(?i)(%s)([\w-]{0,40})((?:%s)?[ \t]*(?:=>|[:=：＝])[ \t]*|%s[ \t]*,[ \t]*(?=[bBuU]?%s))" % (_KW, _Q, _Q, _Q))
_ARG_RE = re.compile(r"(?i)(?<![\w-])(--?[\w-]{0,40}?(?:%s)[\w-]{0,40}[ \t]+)(\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'<>-][^\s\"'<>]*)" % _KW)
_OPEN_RE = re.compile(r"[bBuU]?(\\*[\"'])")
_BARE_RE = re.compile(r"[^\s,;&\"'<>(){}\[\]\\、。）]+")
_HARMLESS = {"true", "false", "null", "none", "undefined", "yes", "no", "ok", "あり", "なし", "有", "無", "無し"}
_PEM_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.S)
_PEM_END_RE = re.compile(r"\A[A-Za-z0-9+/=\s\\]*-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_SHAPES = [re.compile(p) for p in (
    r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}", r"\bgithub_pat_[A-Za-z0-9_]{16,}", r"\bglpat-[\w-]{16,}",
    r"\b[sr]k-[A-Za-z0-9_-]{16,}", r"\b(?:sk|pk|rk|whsec)_[A-Za-z0-9_]{16,}", r"\bxox[a-z]-[A-Za-z0-9-]{10,}", r"\bxapp-[A-Za-z0-9-]{10,}",
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b", r"\bAIza[\w-]{30,}", r"\bya29\.[\w.-]{10,}", r"\b1//0[\w-]{20,}", r"\bGOCSPX-[\w-]{10,}",
    r"\bhf_[A-Za-z0-9]{16,}", r"\bnpm_[A-Za-z0-9]{16,}", r"\bpypi-[\w-]{16,}",
    r"\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*)?")]
_HEAD_RES = [re.compile(p) for p in (            # 前（1 番の組）を残し、後ろを伏せる
    r"(?i)(\b(?:bearer|basic)[ \t]+)[\w.~+/=-]{8,}",
    r"(\b[a-zA-Z][\w+.-]{1,20}://)[^\s/@\"'<>]{1,200}(?=@)",
    r"(?i)(\bcookie [\w.-]{1,60}=)[^\s;,\"'<>]+",
    r"(?i)(hooks\.slack\.com/(?:services|workflows)/)[^\s\"'<>]+",
    r"(?i)(discord(?:app)?\.com/api/webhooks/)[^\s\"'<>]+",
    r"(?i)([?&#;](?:k|key|t|code|sig|signature|auth|pw|pass|sid|state|otp|pin|x-(?:amz|goog)-[\w-]{1,40})=)[^\s&\"'<>#]+")]
_RUN_RE = re.compile(r"[A-Za-z0-9+/_=-]{20,}")
_KEYLIKE_NAME = re.compile(r"(?i)token|secret(?!ar)|passw|credential|cookie|id_rsa|id_ed25519|private|^\.env")
_TIME_RE = re.compile(r"(?m)^\D{0,24}?(20\d\d-[01]\d-[0-3]\d)[T ]([0-2]\d:[0-5]\d:[0-5]\d)")


class BundleError(ValueError):
    """まとめられないわけ（画面に出してよい字）"""


class Bundle:
    """bundle() の戻り値。data 以外は summary() で JSON にできる"""

    def __init__(self, name):
        self.name = name            # 名前の案
        self.data = b""             # zip の中身
        self.path = None            # out を渡したときの場所
        self.files = []             # [{"name", "size"（zip の中の大きさ）, "source_size", "start", "end", "masked", "note"}]
        self.dropped = []           # [{"name", "size", "why"}]
        self.masked = {"secret": 0, "place": 0}
        self.start = self.end = None

    @property
    def size(self):
        return len(self.data)

    def summary(self):
        return {"name": self.name, "size": self.size, "start": self.start, "end": self.end, "files": self.files,
                "dropped": self.dropped, "masked": dict(self.masked)}


def _value_end(text, i):
    """i から始まる値の (中身の頭, 中身の終わり)。値が無ければ None"""
    m = _OPEN_RE.match(text, i)
    if m:
        q, first = m.group(1), m.end()
        line = text.find("\n", first)
        line = line if line >= 0 else len(text)
        j = first
        while True:
            k = text.find(q, j, line)
            if k < 0:                                   # 閉じていない：行の終わりまで
                return first, line
            back = 0
            while k - 1 - back >= first and text[k - 1 - back] == "\\":
                back += 1
            if back == 0 or (len(q) == 1 and back % 2 == 0):   # 逃がした引用符（\" や \\\"）では終わらない
                return first, k
            j = k + len(q)
    if text[i:i + 1] in ("[", "{"):
        depth, j, stop = 0, i, min(len(text), i + 200_000)
        while j < stop:
            c = text[j]
            if c in "\"'":
                k = j + 1
                while k < stop and text[k] != c and text[k] != "\n":
                    k += 2 if text[k] == "\\" else 1
                j = k
            elif c in "[{":
                depth += 1
            elif c in "]}":
                depth -= 1
                if depth == 0:
                    return i, j + 1
            j += 1
        return i, stop
    m = _BARE_RE.match(text, i)
    return (i, m.end()) if m else None


def _mask_keyed(text):
    out, pos, n = [], 0, 0
    for m in _KEY_RE.finditer(text):
        if m.end() <= pos:
            continue
        i = m.end()
        name = (m.group(1) + m.group(2)).lower()
        span = _value_end(text, i)
        if span and re.match(r"authorization|cookie", name) and span[0] == i and text[i] not in "[{":
            line = text.find("\n", i)                   # 頭書き：空白や ; で続くので、行の終わりまで
            span = (i, line if line >= 0 else len(text))
        if not span or span[0] >= span[1]:
            continue
        value = text[span[0]:span[1]]
        if value.startswith(MASK) or value.strip().lower() in _HARMLESS:
            continue
        if re.match(r"tokens|token[_-]?(?:count|usage)", name) and "=" not in value and not re.search(r"[:\[]\s*[\"']|[\"']\s*[,\]]", value) \
                and re.fullmatch(r"[\d.,_kKM]+|[\[{].*", value, re.S):
            continue                                    # AI の語の数（input_tokens=512 など）
        out += [text[pos:span[0]], MASK]
        pos, n = span[1], n + 1
    return "".join(out) + text[pos:], n


def _looks_random(s):
    core = re.sub(r"[^A-Za-z0-9]", "", s)
    if len(core) < 20:
        return False
    kind = ["d" if c.isdigit() else "u" if c.isupper() else "l" for c in core]
    turns = sum(a != b for a, b in zip(kind, kind[1:])) / len(core)
    if min(kind.count("d"), kind.count("u"), kind.count("l")) >= 2:
        return turns >= 0.35
    return len(core) >= 32 and core == s and kind.count("d") >= 4 and turns >= 0.2 and not re.fullmatch(r"[0-9a-fA-F]+", core)


def _mask_secrets(text, secrets=()):
    total = 0
    for s in secrets:
        n = text.count(s)
        if n:
            text, total = text.replace(s, MASK), total + n
    for rx in (_PEM_END_RE, _PEM_RE):
        text, n = rx.subn(MASK, text)
        total += n
    text, n = _mask_keyed(text)
    total += n

    def arg(m):
        nonlocal total
        if m.group(2).lower() in _HARMLESS or m.group(2).strip("\"'") in ("", MASK):
            return m.group(0)
        total += 1
        return m.group(1) + MASK
    text = _ARG_RE.sub(arg, text)
    for rx in _HEAD_RES:
        text, n = rx.subn(lambda m: m.group(1) + MASK, text)
        total += n
    for rx in _SHAPES:
        text, n = rx.subn(MASK, text)
        total += n

    def run(m):
        nonlocal total
        if not _looks_random(m.group(0)):
            return m.group(0)
        total += 1
        return MASK
    return _RUN_RE.sub(run, text), total


def _spellings(value):
    """同じ字の、記録に出うる書き方（正規化・JSON の逃がし・URL の逃がし）。長い順"""
    out = set()
    for form in ("NFC", "NFD"):
        v = unicodedata.normalize(form, str(value))
        out |= {v, json.dumps(v, ensure_ascii=False)[1:-1], json.dumps(v)[1:-1], quote(v), quote(v, safe="")}
    return sorted((x for x in out if x), key=len, reverse=True)


def _place_rules(places):
    """場所・名前を伏せる (正規表現, 置き換え) の一覧。places は {名前: 場所}"""
    pairs = []
    for label, place in places.items():
        p = Path(place).expanduser()
        for v in {str(p), str(p.resolve()), os.path.abspath(p)}:
            if len(v) > 3:
                pairs += [(s, label) for s in _spellings(v)]
    pairs += [(s, "~") for v in {str(Path.home()), str(Path.home().resolve())} if len(v) > 3 for s in _spellings(v)]
    pairs.sort(key=lambda x: -len(x[0]))
    rules = [(re.compile(re.escape(s) + r"(?![A-Za-z0-9_-])"), label) for s, label in dict(pairs).items()]
    rules += [(re.compile(r"(?<![\w.])/(Users|home)/(?!<)[^/\s\"'<>:,;)]+"), r"/\1/<user>"),
              (re.compile(r"(?i)\b([a-z]:\\{1,4}users\\{1,4})(?!<)[^\\\s\"'<>:,;)]+"), r"\1<user>"),
              (re.compile(r"(?:/private)?/var/folders/[^/\s\"']+/[^/\s\"']+"), "<tmp>"),
              (re.compile(r"/Volumes/(?!<)[^/\s\"'<>:,;)]+"), "/Volumes/<volume>")]
    host = socket.gethostname()
    for h in sorted({host, host.split(".")[0]}, key=len, reverse=True):
        if len(h) >= 4 and h.lower() != "localhost":
            rules.append((re.compile(r"(?i)(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(h)), "<host>"))
    rx = _user_re()
    if rx:
        rules.append((rx, "<user>"))
    return rules


def _mask(text, secrets, rules):
    """伏せた字・秘密の数・場所の数。伏せ終わらなければ text は None"""
    found = 0
    for _ in range(4):
        text, n = _mask_secrets(text, secrets)
        found += n
        if not n:
            break
    else:
        return None, found, 0
    places = 0
    for rx, to in rules:
        text, n = rx.subn(to, text)
        places += n
    if any(s in text for s in secrets):
        return None, found, places
    return text, found, places


def _decode(raw, cut):
    """字にする。字でなければ None"""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    raw = re.sub(rb"\0{8,}", b"\n", raw)                # 書いている途中で切り詰めた記録にできる穴
    if b"\0" in raw:
        return None
    if cut:                                             # 途中から読んだ：字の途中を捨てる
        while raw and raw[0] & 0xC0 == 0x80:
            raw = raw[1:]
    text = raw.decode("utf-8-sig", errors="replace")
    if text.count("\ufffd") <= len(text) // 100:
        return text
    try:
        return raw.decode("cp932")                      # Windows の端末の出力
    except UnicodeDecodeError:
        return None


def _is_text_name(name):
    stem = re.sub(r"\.\d{1,3}$", "", name)
    return Path(stem).suffix.lower() in TEXT_SUFFIXES


def _walk(folder, prefix=""):
    """(名前, 場所, stat, 外すわけ) を返す。リンクはたどらない"""
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name)
    except OSError:
        yield prefix.rstrip("/"), folder, None, "フォルダを読めない"
        return
    for e in entries:
        name = prefix + e.name
        try:
            st = e.stat(follow_symlinks=False)
            if e.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400:   # 0x400 は Windows の接合点など
                yield name, e.path, st, "リンク"
            elif e.is_dir(follow_symlinks=False):
                yield from _walk(e.path, name + "/")
            elif not stat.S_ISREG(st.st_mode):
                yield name, e.path, st, "ふつうのファイルでない"
            elif os.stat(e.path, follow_symlinks=False).st_nlink > 1:
                yield name, e.path, st, "ほかの場所とつながったファイル"
            elif _KEYLIKE_NAME.search(e.name):
                yield name, e.path, st, "名前が鍵・合言葉らしい"
            elif not _is_text_name(e.name):
                yield name, e.path, st, "字のファイルでない（伏せられない）"
            else:
                yield name, e.path, st, None
        except OSError:
            yield name, e.path, None, "読めない"


def _read_tail(path, limit):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        cut = size > limit
        if cut:
            f.seek(size - limit)
        return f.read(limit), cut


def _period(text, mtime):
    """記録の行の頭の日時から、期間を取る。無ければ更新の時刻"""
    times = ["%s %s" % m.groups() for m in _TIME_RE.finditer(text)]
    if times:
        return min(times), max(times)
    t = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")
    return t, t


def _manifest(b, version):
    lines = ["%s の log/ のまとめ" % APP_NAME, "", "作った日時: %s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             "app のコミット: %s" % (version or "不明"), "期間: %s 〜 %s" % (b.start or "-", b.end or "-"),
             "伏せた数: 秘密らしい字 %d、場所・名前 %d（%s、~、<app>、<user> などに置き換えた）" % (b.masked["secret"], b.masked["place"], MASK),
             "", "入っているファイル（log/ の下）"]
    lines += ["  %s  %d バイト  %s 〜 %s%s" % (f["name"], f["size"], f["start"], f["end"], "  " + f["note"] if f["note"] else "")
              for f in b.files] or ["  なし"]
    lines += ["", "外したファイル"]
    lines += ["  %s  %s バイト  %s" % (f["name"], "?" if f["size"] is None else f["size"], f["why"]) for f in b.dropped[:300]] or ["  なし"]
    if len(b.dropped) > 300:
        lines.append("  ほか %d 個" % (len(b.dropped) - 300))
    return "\n".join(lines) + "\n"


def bundle(log_dir=None, out=None, secrets=(), paths=None, max_bytes=MAX_ZIP_BYTES):
    """log/ を、秘密らしい字と場所を伏せて 1 つの zip にまとめ、Bundle を返す。決まりは、この節の頭"""
    folder = Path(log_dir or _log_dir or (_current.dir if _current else LOG_DIR))
    if folder.is_symlink() or not folder.is_dir():
        raise BundleError("log フォルダがありません")
    folder = folder.resolve()
    if out is not None:
        out = Path(out).expanduser().resolve()
        if folder == out.parent or folder in out.parents:
            raise BundleError("まとめは log フォルダの外に作ってください")
    places = {"<app>": folder.parent}
    places.update(paths or {})
    rules = _place_rules(places)
    known = sorted({s for v in secrets if v for s in _spellings(v)}, key=len, reverse=True)
    if any(len(str(v)) < 4 for v in secrets if v):
        raise BundleError("伏せる字が短すぎます（4 字以上）")

    b = Bundle("%s_log_%s.zip" % (re.sub(r"[^\w-]", "_", APP_NAME), _stamp()))

    def clean_name(name):
        got = _mask(name, known, rules)[0]
        return got if got is not None else MASK

    def drop(name, st, why):
        b.dropped.append({"name": clean_name(name), "size": st.st_size if st else None, "why": why})

    todo = []
    for name, path, st, why in _walk(folder):
        if why:
            drop(name, st, why)
        else:
            todo.append((name, path, st))
    todo.sort(key=lambda x: (x[0] != "README.txt", -x[2].st_mtime, x[0]))   # 説明を先に、あとは新しい順

    buf = io.BytesIO()
    left, text_left, full = max_bytes - min(60_000, max_bytes // 4), MAX_TEXT_BYTES, None   # 残りは MANIFEST.txt の分
    used = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, path, st in todo:
            if full is None and (len(b.files) >= MAX_FILES or text_left <= 0):
                full = "大きさの上限を超えるので、古い物から外した"
            if full:
                drop(name, st, full)
                continue
            try:
                raw, cut = _read_tail(path, MAX_FILE_BYTES + 256_000)
            except OSError:
                drop(name, st, "読めない")
                continue
            text_left -= len(raw)
            text = _decode(raw, cut)
            if text is None:
                drop(name, st, "字のファイルでない（伏せられない）")
                continue
            text, secret, place = _mask(text, known, rules)
            if text is None:
                drop(name, st, "秘密らしい字を伏せきれない")
                continue
            note, keep = "", MAX_FILE_BYTES
            data = text.encode("utf-8", errors="replace")
            while True:
                if len(data) > keep or cut:
                    data = data[-keep:]
                    data = data[data.find(b"\n") + 1:]
                    note, cut = "大きいので末尾だけ", False
                need = len(zlib.compress(data, 6)) + 2 * len(name.encode()) + 400
                if need <= left or any(f["name"] != "README.txt" for f in b.files) or keep < 2000:
                    break
                keep = min(keep, len(data)) // 2        # いちばん新しい物だけは、末尾を縮めて残す
            if need > left:
                full = "大きさの上限を超えるので、古い物から外した"
                drop(name, st, full)
                continue
            shown = clean_name(name)
            while shown in used:
                shown += "_"
            used.add(shown)
            info = zipfile.ZipInfo("log/" + shown, max(time.localtime(st.st_mtime)[:6], (1980, 1, 1, 0, 0, 0)))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o600 << 16
            z.writestr(info, data)
            left -= need
            first, last = _period(data.decode("utf-8", errors="replace"), st.st_mtime)
            b.files.append({"name": shown, "size": len(data), "source_size": st.st_size, "start": first, "end": last,
                            "masked": secret + place, "note": note})
            b.masked["secret"] += secret
            b.masked["place"] += place
        logs = [f for f in b.files if f["name"] != "README.txt"] or b.files
        if logs:
            b.start, b.end = min(f["start"] for f in logs), max(f["end"] for f in logs)
        z.writestr("MANIFEST.txt", _manifest(b, app_commit(folder.parent) or app_commit()))
    b.data = buf.getvalue()
    if out is not None:
        tmp = out.with_name(out.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(b.data)
        os.replace(tmp, out)
        b.path = out
    return b


if __name__ == "__main__":                              # 手で確かめるとき：python3 applog.py <log フォルダ> <作る zip>
    if len(sys.argv) != 3:
        sys.exit("使い方: python3 applog.py <log フォルダ> <作る zip>")
    print(json.dumps(bundle(sys.argv[1], sys.argv[2]).summary(), ensure_ascii=False, indent=1))
