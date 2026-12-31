// 画面が開いている合図（alive）。このファイルだけで動き、ほかの app にもそのまま写して使える。
//
// 何をするか:
//   - 30 秒ごとと、タブが見える状態に戻ったときに、ページと同じ場所の ./api/alive へ POST を送る。
//     サーバーはこの合図（とほかの要求）が一定の時間（既定 10 分）来なければ、自分で止まる。
//     つまり、画面を閉じて放っておくと裏のプログラムも止まる。
//   - 合図が 2 回続けて届かなかったら（つながらない・2xx でない）、裏のプログラムが止まったとみなし、
//     画面のいちばん上に知らせと「もう一度確かめる」のボタンを出す。そのあとも 30 秒ごとに試し、届いたら知らせを消す。
//     ページは読み込み直さない（保存していない編集を画面に持つ app で、編集が消えないように）。
//   - 知らせが出ている間は、画面の高さが帯の分だけ低くなったように見せる（下の「帯の分を空ける」）。
//     上の操作も下の欄も隠れない。消えたら、元の形に戻す。
//
// サーバー側に要るもの:
//   POST /api/alive … 2xx を返すだけでよい（例: {"ok": true, "idle_minutes": 10}）。
//   受けた時刻を覚え、その時刻から決めた時間が過ぎたら止まる見張りを持つこと。
//
// 使い方: <script src="./assets/alive.js"></script> を置くだけ（設定は無い）。
//   app の側に書き足しは要らない。ただし、次の物はここから分からないので、ずらさない。
//     - app の JS が window.innerHeight などから px で決めた高さと、JS が style に px で書いた top（マウスの所に出すメニューなど）
//     - 固定の <canvas>・shadow DOM の中・::before と ::after・よその場所から読んだ CSS
//   JS で高さを決める app は、帯の高さ（<html> の --app-alive-h。出ている間だけある）を引く。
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

  // ---- 帯の分を空ける ----
  // CSS の vh と、上に固定・上に付いて残る物の場所を、帯の高さ（--app-alive-h）を引いた式に書き換える。
  //   sheets  … 書き換えた CSS の決まり [{style, was, mine}]
  //   places  … 書き換えた要素 {el, attr, was, mine, set: {名前: [前の値, 前の優先, 書いた値]}}
  // 高さがまだ決まっていない間は 0 とみなす。無いままだと式が無効になって高さが auto になり、中の欄の送った位置が先頭に戻る
  var H = "var(--app-alive-h, 0px)";
  var html = document.documentElement;
  var sheets = [], places = [], selectors = [], watcher = null, sizes = null, timer = 0, changed = [];

  // 字の中の vh を、帯を除いた高さの割合に替える（"…"・url(…) の中は見ない）
  function lessVh(css) {
    return css.replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|url\([^)]*\)|(^|[^\w.#-])([+-]?(?:\d+\.?\d*|\.\d+))([sld]?vh)\b/gi, function (all, head, n, unit) {
      return unit === undefined ? all : head + "calc(" + n + unit + " - " + n / 100 + " * " + H + ")";
    });
  }
  function lessPercent(value) {
    var out = value.replace(/(-?(?:\d+\.?\d*|\.\d+))%/g, function (all, n) { return "(" + n + "% - " + n / 100 + " * " + H + ")"; });
    return "calc(" + out + ")";
  }

  function readRules(list, parent) {
    for (var i = 0; i < list.length; i++) {
      var rule = list[i], own = parent;
      if (rule.type === 7) continue;                                   // @keyframes
      if (rule.styleSheet) readSheet(rule.styleSheet);                 // @import
      if (rule.selectorText) {
        own = rule.selectorText;
        if (parent) own = own.indexOf("&") >= 0 ? own.replace(/&/g, ":is(" + parent + ")") : ":is(" + parent + ") :is(" + own + ")";
      }
      if (rule.style && !sheets.some(function (r) { return r.style === rule.style; })) {
        var was = rule.style.cssText, next = /vh/i.test(was) ? lessVh(was) : was;
        if (next !== was) {
          rule.style.cssText = next;
          sheets.push({ style: rule.style, was: was, mine: rule.style.cssText });
        }
      }
      if (own && rule.style && /fixed|sticky|absolute/.test(rule.style.position) && selectors.indexOf(own) < 0) selectors.push(own);
      if (rule.cssRules) readRules(rule.cssRules, own);
    }
  }
  function readSheet(sheet) {
    var rules;
    try { rules = sheet.cssRules; } catch (error) { return; }          // よその場所の CSS は読めない
    if (rules) readRules(rules, "");
  }
  function readSheets() {
    [].forEach.call(document.styleSheets, readSheet);
    [].forEach.call(document.adoptedStyleSheets || [], readSheet);
  }

  // 画面（またはページの始まり）を基準に置かれているか。間の要素が基準なら、その要素と一緒に動くので触らない
  function onViewport(el, position) {
    if (position === "fixed" && el.matches("dialog:modal")) return true;
    for (var p = el.parentElement; p; p = p.parentElement) {
      var c = getComputedStyle(p);
      if (position === "sticky") {
        if (p === html) return true;
        if (p === document.body && getComputedStyle(html).overflowY === "visible") continue;
        if (/auto|scroll|hidden/.test(c.overflowY + c.overflowX)) return false;
        continue;
      }
      if (position === "absolute" && c.position !== "static") return false;
      if (c.transform !== "none" || c.perspective !== "none" || c.filter !== "none" || (c.backdropFilter || "none") !== "none" ||
          (c.translate || "none") !== "none" || (c.rotate || "none") !== "none" || (c.scale || "none") !== "none" ||
          /paint|layout|strict|content/.test(c.contain) || /transform|filter|perspective/.test(c.willChange)) return false;
    }
    return true;
  }

  // CSS に書いてある値（% や auto のまま）。読む口が無いブラウザ（Firefox）では、top だけを px で返す
  function declared(el, name) {
    if (el.computedStyleMap) { var v = el.computedStyleMap().get(name); return v ? String(v) : ""; }
    return name === "top" ? getComputedStyle(el).top : "";
  }

  function known(el) {
    for (var i = 0; i < places.length; i++) if (places[i].el === el) return places[i];
    return null;
  }
  function place(el) {
    if (el.id === BANNER_ID || known(el)) return;
    var item = { el: el, attr: el.getAttribute("style"), was: el.style.cssText, set: {} }, inline = el.style.top, names = [];
    function put(name, value, priority) {
      if (!item.set[name]) item.set[name] = [el.style.getPropertyValue(name), el.style.getPropertyPriority(name)];
      el.style.setProperty(name, value, priority);
      item.set[name][2] = el.style.getPropertyValue(name);
    }
    if (/vh/i.test(item.was)) {                                        // 要素の style に直に書いた vh
      [].slice.call(el.style).forEach(function (name) {
        var value = el.style.getPropertyValue(name), next = lessVh(value);
        if (next !== value) put(name, next, el.style.getPropertyPriority(name));
      });
    }
    var position = getComputedStyle(el).position;
    if (el === html) {
      put("margin-top", "calc(" + (declared(el, "margin-top") || "0px") + " + " + H + ")", "important");
      names = ["height", "min-height", "max-height"];
    } else if (/fixed|sticky|absolute/.test(position) && el.tagName !== "CANVAS" && onViewport(el, position)) {
      var top = declared(el, "top");
      // JS が px で決めた場所（メニューなど）は、見えている画面から測ってあるので動かさない
      if (top && top !== "auto" && (!inline || /%|vh/.test(inline) || parseFloat(inline) === 0)) put("top", "calc(" + lessPercent(top) + " + " + H + ")", "important");
      if (position !== "sticky") names = ["bottom", "height", "min-height", "max-height"];
    }
    names.forEach(function (name) {
      var value = declared(el, name);
      if (value.indexOf("%") >= 0) put(name, lessPercent(value), "important");
    });
    if (!Object.keys(item.set).length) return;
    item.mine = el.style.cssText;
    places.push(item);
  }
  function unplace(item) {
    var el = item.el, style = el.style;
    if (style.cssText === item.mine) {
      if (item.attr === null) { el.removeAttribute("style"); return; }
      style.cssText = item.was;
      if (el.getAttribute("style") !== item.attr) {                    // 書き方（空白など）まで元に戻す
        el.setAttribute("style", item.attr);
        if (style.cssText !== item.was) style.cssText = item.was;      // CSP で属性が効かない所
      }
      return;
    }
    Object.keys(item.set).forEach(function (name) {                    // 出ている間に app が書き換えた所は、残す
      var before = item.set[name];
      if (style.getPropertyValue(name) !== before[2]) return;
      if (before[0]) style.setProperty(name, before[0], before[1]); else style.removeProperty(name);
    });
    if (item.attr === null && !el.getAttribute("style")) el.removeAttribute("style");
  }
  function findPlaces() {
    selectors.concat("[style*=position]", "[style*=vh]", "dialog[open]").forEach(function (selector) {
      var found = [];
      try { found = document.querySelectorAll(selector); } catch (error) { /* 読めない選び方 */ }
      [].forEach.call(found, place);
    });
  }

  function watch() {
    watcher.observe(html, { subtree: true, childList: true, attributes: true, attributeFilter: ["class", "style", "open", "hidden"] });
  }
  // app が画面を作り替えたら、新しい物と class の変わった物だけを見直す
  function onChange(records) {
    records.forEach(function (r) {
      if (r.type === "attributes") { if (r.attributeName !== "style" && changed.indexOf(r.target) < 0) changed.push(r.target); }
      else [].forEach.call(r.addedNodes, function (n) { if (/^(STYLE|LINK)$/.test(n.nodeName)) changed.sheet = true; });
    });
    if (!timer) timer = setTimeout(function () { timer = 0; refresh(false); }, 50);
  }
  // 測り直す間は元の高さに戻るので、下まで送ってある欄は位置が詰まる。その前の位置を控える
  function scrolledIn(items) {
    var out = [];
    items.forEach(function (item) {
      [item.el].concat([].slice.call(item.el.querySelectorAll("*"))).forEach(function (el) {
        if (el.scrollTop || el.scrollLeft) out.push({ el: el, x: el.scrollLeft, y: el.scrollTop });
      });
    });
    return out;
  }
  function refresh(all) {
    if (!watcher) return;
    watcher.disconnect();
    if (changed.sheet) readSheets();
    var again = places.filter(function (item) { return item.el !== html && (all || !item.el.isConnected || changed.indexOf(item.el) >= 0); });
    var scrolled = scrolledIn(again);
    again.forEach(unplace);
    places = places.filter(function (item) { return again.indexOf(item) < 0; });
    changed = [];
    findPlaces();
    scrolled.forEach(function (o) {
      if (o.el.scrollTop !== o.y || o.el.scrollLeft !== o.x) o.el.scrollTo({ left: o.x, top: o.y, behavior: "instant" });
    });
    watch();
  }
  function onResize() { refresh(true); }

  function keepScroll(work) {
    var x = window.scrollX, y = window.scrollY;
    work();
    if (window.scrollX !== x || window.scrollY !== y) window.scrollTo({ left: x, top: y, behavior: "instant" });
  }
  function makeRoom(box) {
    function measure() { html.style.setProperty("--app-alive-h", Math.ceil(box.getBoundingClientRect().height) + "px"); }
    keepScroll(function () {
      readSheets();
      place(html);
      measure();
      findPlaces();
    });
    watcher = new MutationObserver(onChange);
    watch();
    if (window.ResizeObserver) { sizes = new ResizeObserver(measure); sizes.observe(box); }
    window.addEventListener("resize", onResize);
  }
  function giveBack() {
    if (!watcher) return;
    watcher.disconnect();
    watcher = null;
    if (sizes) sizes.disconnect();
    window.removeEventListener("resize", onResize);
    clearTimeout(timer);
    timer = 0;
    keepScroll(function () {
      html.style.removeProperty("--app-alive-h");
      places.forEach(unplace);
      sheets.forEach(function (r) { if (r.style.cssText === r.mine) r.style.cssText = r.was; });
    });
    sheets = []; places = []; selectors = []; changed = [];
  }

  function showBanner() {
    if (document.getElementById(BANNER_ID) || !document.body) return;
    var box = document.createElement("div");
    box.id = BANNER_ID;
    box.setAttribute("role", "alert");
    // 自前の地と字の色を持つので、明るい画面でも暗い画面でも読める。狭い幅でも、ボタン 1 つ分の高さに収める
    box.style.cssText = [
      "position:fixed", "top:0", "left:0", "right:0", "z-index:2147483000", "box-sizing:border-box", "margin:0",
      "display:flex", "align-items:center", "justify-content:center", "gap:8px 16px",
      "padding:2px 8px 2px 12px", "background:#fff3c4", "color:#1f1a00", "border-bottom:2px solid #8a6d00",
      "font:clamp(13px,calc(10px + .8vw),16px)/1.3 system-ui,-apple-system,'Segoe UI','Hiragino Sans','Yu Gothic UI',Meiryo,sans-serif"
    ].join(";");

    var text = document.createElement("span");
    text.style.cssText = "flex:0 1 auto;min-width:0";
    text.textContent = "プログラムが止まっています。アイコンから開き直してください。";

    var button = document.createElement("button");
    button.type = "button";
    button.textContent = "確かめる";
    button.setAttribute("aria-label", "もう一度確かめる");
    button.style.cssText = [
      "flex:none", "box-sizing:border-box", "width:auto", "height:44px", "min-width:44px", "margin:0", "padding:0 12px", "font:inherit", "font-weight:600",
      "color:#ffffff", "background:#5b4700", "border:1px solid #1f1a00", "border-radius:8px", "cursor:pointer"
    ].join(";");
    button.addEventListener("click", function () { beat(); });

    box.appendChild(text);
    box.appendChild(button);
    document.body.appendChild(box);
    try { makeRoom(box); } catch (error) { giveBack(); console.error(error); }   // 空けられなくても、知らせは出す
  }

  function hideBanner() {
    var box = document.getElementById(BANNER_ID);
    if (!box) return;
    giveBack();
    if (box.parentNode) box.parentNode.removeChild(box);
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
