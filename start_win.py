"""paper_reader を開く（Windows 用。start.command と同じ役目を、OS を選ばない Python で書いたもの）。

  python start_win.py               サーバー（server.py）を動かす。ブラウザはサーバーが開く
  python start_win.py --no-browser  ブラウザを開かない（確かめ用）
初回は .venv を作り、requirements.txt の部品を入れる（数分かかる）。config.json が無ければ config.example.json から作る。
空いているポート探し（8796 から。環境変数 PAPER_READER_PORT で変えられる）・同じ版が動いていればそれを開く・前の版との入れ替えは、
server.py（部品 web_server.py）がする。論文の置き場（data_root）の違う paper_reader は別の物と見て、開かず、止めもしない。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = 8796


def serve(cmd: list[str]) -> int:
    """サーバーをこのウインドウで動かし、終わるまで待つ。止めるのは Ctrl+C かウインドウを閉じる"""
    proc = subprocess.Popen(cmd, cwd=str(HERE))
    try:
        return proc.wait()
    except KeyboardInterrupt:                    # Ctrl+C はサーバーにも届く。片付けを待つ
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.terminate()
        return 0


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def main(argv: list[str]) -> int:
    browser = "--no-browser" not in argv
    if not (HERE / "server.py").is_file():
        print("server.py がありません。update.bat で取り込んでください。")
        return 1
    config = HERE / "config.json"
    if not config.is_file():
        shutil.copyfile(HERE / "config.example.json", config)
        print("config.json を作りました（data_root: data）。")
    py = venv_python(HERE / ".venv")
    if not py.is_file():
        print("初回の準備: .venv を作って部品を入れます（数分かかります）。")
        subprocess.check_call([sys.executable, "-m", "venv", str(HERE / ".venv")])
        subprocess.check_call([str(py), "-m", "pip", "install", "-q", "-r", str(HERE / "requirements.txt")])
    print("サーバーを動かします。止めるときは、このウインドウで Ctrl+C を押すか、ウインドウを閉じます。", flush=True)
    cmd = [str(py), str(HERE / "server.py"), "--port", os.environ.get("PAPER_READER_PORT") or str(PORT), "--config", str(config)]
    return serve(cmd if browser else cmd + ["--no-open"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
