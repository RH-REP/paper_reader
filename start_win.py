"""paper_reader を開く（Windows 用。start.command と同じ役目を、OS を選ばない Python で書いたもの）。

  python start_win.py               サーバー（server.py）を立ててブラウザで開く。もう動いていれば、その画面を開く
  python start_win.py --no-browser  ブラウザを開かない（確かめ用）
初回は .venv を作り、requirements.txt の部品を入れる（数分かかる）。config.json が無ければ config.example.json から作る。
ポートは 8796〜8805。start.command は動いているサーバーを立て直すが、こちらは立て直さずにその画面を開く
（立て直すときは、サーバーのウインドウを閉じてから開き直す）。
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORTS = range(8796, 8806)


def is_open(port: int) -> bool:
    """その口で何かが待ち受けているか（つないで確かめる。Windows では bind では確かめにならない）"""
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, port)) == 0


def fetch(url: str, timeout: float = 2.0) -> str | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read(200_000).decode("utf-8", "replace")
    except (OSError, ValueError):
        return None


def show(url: str, browser: bool) -> None:
    print(f"開きました: {url}" if browser else f"動いています: {url}")
    if browser:
        webbrowser.open(url)


def serve(cmd: list[str], url: str, check, browser: bool) -> int:
    """サーバーをこのウインドウで動かし、応えたらブラウザで開く。止めるのは Ctrl+C かウインドウを閉じる"""
    proc = subprocess.Popen(cmd, cwd=str(HERE))
    try:
        for _ in range(100):
            if proc.poll() is not None:
                print("サーバーが起きませんでした。上のメッセージを確かめてください。")
                return proc.returncode or 1
            if check(url):
                show(url, browser)
                break
            time.sleep(0.2)
        else:
            print("サーバーが応答しませんでした。")
            proc.terminate()
            return 1
        print("止めるときは、このウインドウで Ctrl+C を押すか、ウインドウを閉じます。")
        return proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        return 0


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def is_this_app(url: str) -> bool:
    return "data_root" in (fetch(url.rstrip("/") + "/api/health") or "")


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
    port = None
    for p in PORTS:
        url = f"http://{HOST}:{p}/"
        if is_open(p):
            if is_this_app(url):
                print("もう動いています。")
                show(url, browser)
                return 0
            continue
        port = p
        break
    if port is None:
        print("8796〜8805 に空きポートがありません。")
        return 1
    cmd = [str(py), str(HERE / "server.py"), "--no-open", "--port", str(port), "--config", str(config)]
    return serve(cmd, f"http://{HOST}:{port}/", is_this_app, browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
