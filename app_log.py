# 記録（log/）の、この app だけの決まり。applog.py は shared_modules の部品の写しなので（ここでは直さない）、名前と字はここから渡す。
# 書き先は log/server.log（2 MB で server.log.1〜3 へ回す）。合言葉・トークンと、論文・音声・単語帳の中身は書かない。
import applog
from applog import AppLog, scrub  # noqa: F401  server.py が使う

applog.configure("paper_reader", """paper_reader の記録（改善・不具合の相談では、このフォルダごと写して渡す。論文・音声・単語帳の中身は入っていない）

server.log(.1〜.3)  サーバーの出来事。起動のたびに版・Python・設定の要点を書く
terminal.log        端末への出力（起動の失敗などもここに出る）
faulthandler.log    Python ごと落ちたときの場所
crash/              例外で止まったときのレポート（report.md）
""")


def code_version():
    """コードの版（.git があればコミットの頭 7 桁）"""
    return applog.app_commit() or "unknown"
