#!/bin/zsh
# launcher: no-terminal
# ↑ ランチャーの .app はこの印を見て、ターミナルを出さずに裏でこの起動口を走らせる（出力は log/launch.log）。
# paper_reader の起動口。コードはこのフォルダ（開発側 repo の clone。update.command で pull して
# 取り込む。直すのは開発側）。設定（config.json）・取り込んだ論文（data/）もこのフォルダ。
# 初回は .venv を作って pymupdf / pysbd を入れる（ネットが要る）。
# 起動の前に最新を取り込む（update.command --auto。取り込めなくても今の版で続ける）。取り込んだ新しい start.command で開き直す
if [[ -z "${APP_START_UPDATED:-}" && -x "${0:A:h}/update.command" ]]; then
  "${0:A:h}/update.command" --auto
  [[ -x "${0:A}" ]] && APP_START_UPDATED=1 exec "${0:A}" "$@"
fi
set -euo pipefail

export PATH="$HOME/.pyenv/shims:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

USE_DIR="${0:A:h}"
CONFIG_FILE="$USE_DIR/config.json"
mkdir -p "$USE_DIR/log"
LOG_FILE="$USE_DIR/log/terminal.log"            # 記録は log/ 1か所（server.log・クラッシュのレポートも log/）
VENV="$USE_DIR/.venv"

if [[ ! -f "$USE_DIR/server.py" ]]; then
  echo "server.py がありません: $USE_DIR"
  echo "update.command を実行して開発側からコードを取り込んで（pull して）ください。"
  exit 1
fi
if [[ ! -f "$CONFIG_FILE" ]]; then
  cp "$USE_DIR/config.example.json" "$CONFIG_FILE"
  echo "config.json を作りました（data_root: data）。"
fi

BASE_PY="$HOME/.pyenv/versions/3.11.8/bin/python3"
[[ -x "$BASE_PY" ]] || BASE_PY="$(command -v python3)"
if [[ ! -x "$VENV/bin/python" ]]; then
  echo "初回の準備: $VENV を作って依存を入れます。"
  "$BASE_PY" -m venv "$VENV"
  "$VENV/bin/pip" install -q -r "$USE_DIR/requirements.txt"
fi
PYTHON_BIN="$VENV/bin/python"
for d in /opt/homebrew/share/tessdata /usr/local/share/tessdata; do
  if [[ -f "$d/eng.traineddata" ]]; then export TESSDATA_PREFIX="$d"; break; fi
done

START_PORT="${PAPER_READER_PORT:-8796}"
cd "$USE_DIR"
touch "$LOG_FILE"
SEEN="$(wc -c <"$LOG_FILE")"                     # 前の起動の分は読まない
# 切り離して起こす。ブラウザはここで開くので、サーバーには開かせない（--no-open）。
# 空いているポート探し・同じ版が動いていればそれを開く・前の版との入れ替えは、server.py（部品 web_server.py）がする。
# 論文の置き場（data_root）の違う paper_reader は別の物と見て、開かず、止めもしない
PYTHONUNBUFFERED=1 nohup "$PYTHON_BIN" "$USE_DIR/server.py" --port "$START_PORT" --config "$CONFIG_FILE" --no-open "$@" >>"$LOG_FILE" 2>&1 </dev/null &
SERVER_PID=$!
# サーバーが書いた住所（http://127.0.0.1:<ポート>/）を記録から読み、paper_reader が応えるまで待つ（前の版の片付けを含めて 30 秒まで）
for _ in {1..150}; do
  URL="$(tail -c "+$((SEEN + 1))" "$LOG_FILE" | sed -nE 's#^paper_reader (を開いています|はもう動いています): (http://127\.0\.0\.1:[0-9]+/).*#\2#p' | tail -n 1)"
  if [[ -n "$URL" ]] && curl -fsS --max-time 2 "${URL}api/meta" 2>/dev/null | grep -q '"app": *"paper_reader"'; then
    open "$URL"
    echo "開きました: $URL"
    echo "ログ: $LOG_FILE"
    exit 0
  fi
  [[ -z "$URL" ]] && ! kill -0 "$SERVER_PID" 2>/dev/null && break
  sleep 0.2
done

if kill -0 "$SERVER_PID" 2>/dev/null; then
  echo "サーバーが 30 秒たっても答えません（まだ動いています。pid $SERVER_PID）。ログの末尾（$LOG_FILE）:"
else
  echo "サーバーを起動できませんでした。ログの末尾（$LOG_FILE）:"
fi
tail -n 20 "$LOG_FILE" 2>/dev/null || true
exit 1
