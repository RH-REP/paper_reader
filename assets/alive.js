// 画面が開いている合図（alive）。このファイルだけで動き、ほかの app にもそのまま写して使える。
//
// 何をするか:
//   - 30 秒ごとと、タブが見える状態に戻ったときに、ページと同じ場所の ./api/alive へ POST を送る。
//     サーバーはこの合図（とほかの要求）が一定の時間（既定 10 分）来なければ、自分で止まる。
//     つまり、画面を閉じて放っておくと裏のプログラムも止まる。
//   - 合図が 2 回続けて届かなかったら（つながらない・2xx でない）、裏のプログラムが止まったとみなし、
//     画面のいちばん上に知らせと「もう一度確かめる」のボタンを出す。そのあとも 30 秒ごとに試し、届いたら知らせを消す。
//     ページは読み込み直さない（保存していない編集を画面に持つ app で、編集が消えないように）。
//
// サーバー側に要るもの:
//   POST /api/alive … 2xx を返すだけでよい（例: {"ok": true, "idle_minutes": 10}）。
//   受けた時刻を覚え、その時刻から決めた時間が過ぎたら止まる見張りを持つこと。
//
// 使い方: <script src="./assets/alive.js"></script> を置くだけ（設定は無い）。
(function () {
  "use strict";
  if (window.__appAliveInstalled) return;
  window.__appAliveInstalled = true;
  // file:// で開いた単体の HTML には相手がいないので、何もしない
  if (!/^https?:$/.test(location.protocol)) return;

  var INTERVAL_MS = 30000;
  var FAILS_BEFORE_BANNER = 2;
  var BANNER_ID = "app-alive-banner";
  var fails = 0;
  var busy = false;

  function showBanner() {
    if (document.getElementById(BANNER_ID) || !document.body) return;
    var box = document.createElement("div");
    box.id = BANNER_ID;
    box.setAttribute("role", "alert");
    // 自前の地と字の色を持つので、明るい画面でも暗い画面でも読める
    box.style.cssText = [
      "position:fixed", "top:0", "left:0", "right:0", "z-index:2147483000",
      "display:flex", "flex-wrap:wrap", "align-items:center", "justify-content:center", "gap:8px 16px",
      "padding:10px 16px", "background:#fff3c4", "color:#1f1a00",
      "border-bottom:2px solid #8a6d00", "box-shadow:0 2px 8px rgba(0,0,0,.25)",
      "font:16px/1.6 system-ui,-apple-system,'Segoe UI','Hiragino Sans','Yu Gothic UI',Meiryo,sans-serif"
    ].join(";");

    var text = document.createElement("span");
    text.style.cssText = "flex:1 1 20em;max-width:46em";
    text.textContent = "この画面の裏で動いていたプログラムは止まっています。" +
      "起動のアイコンからもう一度開いてください。つながると、この知らせは消えます。";

    var button = document.createElement("button");
    button.type = "button";
    button.textContent = "もう一度確かめる";
    button.style.cssText = [
      "min-height:44px", "min-width:44px", "padding:8px 18px", "font:inherit", "font-weight:600",
      "color:#ffffff", "background:#5b4700", "border:1px solid #1f1a00", "border-radius:8px", "cursor:pointer"
    ].join(";");
    button.addEventListener("click", function () { beat(); });

    box.appendChild(text);
    box.appendChild(button);
    document.body.appendChild(box);
  }

  function hideBanner() {
    var box = document.getElementById(BANNER_ID);
    if (box && box.parentNode) box.parentNode.removeChild(box);
  }

  function onResult(ok) {
    busy = false;
    if (ok) {
      fails = 0;
      hideBanner();
      return;
    }
    fails += 1;
    if (fails >= FAILS_BEFORE_BANNER) showBanner();
  }

  function beat() {
    if (busy) return;
    busy = true;
    var request;
    try {
      request = fetch("./api/alive", { method: "POST", keepalive: true, cache: "no-store" });
    } catch (error) {
      onResult(false);
      return;
    }
    request.then(function (response) { onResult(response.ok); }, function () { onResult(false); });
  }

  setInterval(beat, INTERVAL_MS);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") beat();
  });
  beat();
})();
