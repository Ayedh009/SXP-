/* خريطة الجاما: شموع 5 دقائق + خطوط جدار الكول والبوت المتدرجة + صفر الجاما + المغناطيس + أعمدة C1-C5 و P1-P5. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var G = null, BARS = [];
  var CALL = ["#f0563b", "#e8662f", "#dc7724", "#c9821a", "#b98a14"], PUT = ["#10d0c0", "#14bcae", "#17aa9e", "#1b998f", "#1f8a82"];
  var fmt = function (n) { return Math.round(n).toLocaleString("en-US"); };
  var FONT = 'system-ui,-apple-system,"Noto Sans Arabic",Tahoma,sans-serif';

  function draw() {
    var cv = $("gmap"); if (!cv || !G || G.empty) return;
    var W = cv.clientWidth, H = cv.clientHeight; if (!W || !H) return;
    var dpr = window.devicePixelRatio || 1;
    cv.width = W * dpr; cv.height = H * dpr;
    var x = cv.getContext("2d"); x.scale(dpr, dpr);
    var side = 74, top = 108, bottom = 16, left = 6, right = W - side;
    var step = 5.5, n = Math.max(20, Math.floor((right - left - 8) / step)), bars = BARS.slice(-n);
    step = (right - left - 8) / Math.max(bars.length, 1);
    var live = parseFloat((($("px") || {}).textContent || "").replace(/,/g, ""));
    var price = isFinite(live) ? live : bars.length ? bars[bars.length - 1][4] : G.price;

    var vals = [G.call_wall, G.put_wall, G.zg, price];      // المقياس على الشموع والجدران، والسترايكات البعيدة تنرص عند الحواف
    bars.forEach(function (b) { vals.push(b[2], b[3]); });
    vals = vals.filter(function (v) { return v; });
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    var pad = Math.max((hi - lo) * 0.25, (110 - (hi - lo)) / 2, 12); lo -= pad; hi += pad;
    var Y = function (p) { return top + (hi - p) / (hi - lo) * (H - top - bottom); };
    var X = function (i) { return left + i * step + step / 2; };

    function line(x1, y1, x2, y2, col, w, dash) {
      x.strokeStyle = col; x.lineWidth = w; x.setLineDash(dash || []);
      x.beginPath(); x.moveTo(x1, y1); x.lineTo(x2, y2); x.stroke(); x.setLineDash([]);
    }
    function text(t, px, py, col, size, align, bold) {
      x.fillStyle = col; x.font = (bold ? "700 " : "400 ") + size + "px " + FONT; x.textAlign = align || "center";
      x.textBaseline = "middle"; x.direction = /[\u0600-\u06FF]/.test(t) ? "rtl" : "ltr"; x.fillText(t, px, py);
    }
    x.fillStyle = "#0b0f17"; x.fillRect(0, 0, W, H);
    for (var g = 0; g <= 10; g++) line(0, 14 + g * (H - 28) / 10, W, 14 + g * (H - 28) / 10, "#161c28", 1);

    // صفر الجاما
    if (G.zg) { line(0, Y(G.zg), right, Y(G.zg), "#8b93a3", 1, [5, 4]); text("صفر الجاما " + fmt(G.zg), left + 48, Y(G.zg) - 9, "#aab2c0", 11); }

    // الشموع
    bars.forEach(function (b, i) {
      var up = b[4] >= b[1], col = up ? "#26a671" : "#e0524c", cx = X(i);
      line(cx, Y(b[2]), cx, Y(b[3]), col, 1);
      x.fillStyle = col; x.fillRect(cx - step * 0.33, Math.min(Y(b[1]), Y(b[4])), step * 0.66, Math.max(1, Math.abs(Y(b[1]) - Y(b[4]))));
    });

    // الجدران المتدرجة: متصلة من وقت أول قراءة، ومنقطة قبلها (ما عندنا قراءة لذاك الوقت)
    var hist = (G.history && G.history.length ? G.history : [{ t: G.updated, cw: G.call_wall, pw: G.put_wall }]);
    function wall(key, col, label, below) {
      var j = -1, prev = null, first = null, lastV = hist[hist.length - 1][key];
      x.strokeStyle = col; x.lineWidth = 2.5; x.beginPath();
      bars.forEach(function (b, i) {
        var end = b[0] + 300;
        while (j + 1 < hist.length && hist[j + 1].t <= end) j++;
        if (j < 0 || !hist[j][key]) return;
        var y = Y(hist[j][key]);
        if (prev === null) { x.moveTo(X(i) - step / 2, y); first = i; } else if (y !== prev) x.lineTo(X(i) - step / 2, y);
        x.lineTo(X(i) + step / 2, y); prev = y;
      });
      x.stroke();
      if (!lastV) return;
      var until = first === null ? right - 2 : X(first) - step / 2, early = null;
      hist.some(function (h) { if (h[key]) { early = h[key]; return true; } return false; });
      if (until > left + 2) line(left, Y(early), until, Y(early), col, 2, [3, 4]);
      if (prev === null) line(right - 14, Y(lastV), right, Y(lastV), col, 2.5);
      else line(right - 8, Y(lastV), right, Y(lastV), col, 2.5);
      text(label + " " + fmt(lastV), left + (right - left) * 0.62, Y(lastV) + (below ? 12 : -11), col, 13, "center", true);
    }
    wall("cw", "#f4603f", "جدار الكول", false);
    wall("pw", "#12d2c2", "جدار البوت", true);

    // أعمدة C1-C5 و P1-P5 على سعر السترايك
    var rows = [];
    function collect(list, cols, tag, nudge) {
      var mx = Math.max.apply(null, (list || []).map(function (r) { return Math.abs(r[1]); }).concat([1]));
      (list || []).forEach(function (r, i) { rows.push({ k: r[0], y: Y(r[0]) + nudge, tail: Math.abs(r[1]) / mx, col: cols[i], tag: tag + (i + 1) }); });
    }
    collect(G.top_c, CALL, "C", 0); collect(G.top_p, PUT, "P", 0);
    rows.sort(function (a, b) { return a.y - b.y; });
    var yMin = 18, yMax = H - 12, i;
    for (i = 0; i < rows.length; i++) rows[i].y = Math.max(rows[i].y, i ? rows[i - 1].y + 15 : yMin);
    for (i = rows.length - 1; i >= 0; i--) rows[i].y = Math.min(rows[i].y, i < rows.length - 1 ? rows[i + 1].y - 15 : yMax);
    var bx = W - 60, bw = 38;
    rows.forEach(function (r) {
      var len = 8 + r.tail * 30;
      line(bx - len - 14, r.y, bx - len, r.y, "#3a4356", 1);
      x.globalAlpha = 0.45; x.fillStyle = r.col; x.fillRect(bx - len, r.y - 3.5, len, 7); x.globalAlpha = 1;
      x.fillRect(bx, r.y - 7, bw, 14);
      text(fmt(r.k), bx + bw / 2, r.y + 0.5, "#05080d", 10, "center", true);
      text(r.tag, W - 11, r.y + 0.5, "#c6ccd8", 11);
    });

    // المغناطيس
    if (G.magnet) {
      var mx = Math.max(left + 40, Math.min(right - 40, X(bars.length - 1) - 34)), my = Y(G.magnet);
      x.shadowColor = "#facc15"; x.shadowBlur = 12; x.fillStyle = "#facc15";
      x.beginPath(); x.arc(mx, my - 13, 7, Math.PI * 0.85, Math.PI * 0.15); x.lineTo(mx, my); x.closePath(); x.fill();
      x.shadowBlur = 0; x.fillStyle = "#0b0f17"; x.beginPath(); x.arc(mx, my - 14, 2.6, 0, 7); x.fill();
      x.fillStyle = "#2a2410ee"; x.fillRect(mx - 30, my + 5, 60, 18);
      x.strokeStyle = "#facc15"; x.lineWidth = 1; x.strokeRect(mx - 30, my + 5, 60, 18);
      text("المغناطيس", mx, my + 14, "#fde68a", 11, "center", true);
    }

    // صندوق الأرقام
    var pct = function (w) { if (!w) return "—"; var v = (w - price) / price * 100; return (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(1) + "%"; };
    var move = "ثابتة";
    for (var h = hist.length - 2; h >= 0; h--) {
      var d = (G.call_wall - hist[h].cw) || (G.put_wall - hist[h].pw);
      if (d) { move = d > 0 ? "صعدت ▲" : "نزلت ▼"; break; }
    }
    var info = [["بُعد الكول", pct(G.call_wall)], ["بُعد البوت", pct(G.put_wall)],
      ["الممر", G.call_wall && G.put_wall ? Math.round(G.call_wall - G.put_wall) + " نقطة" : "—"], ["تحرك الجدران", move]];
    x.fillStyle = "#151b27f2"; x.strokeStyle = "#2b3446"; x.lineWidth = 1;
    x.beginPath(); if (x.roundRect) x.roundRect(8, 8, 172, 84, 8); else x.rect(8, 8, 172, 84); x.fill(); x.stroke();
    info.forEach(function (r, i) {
      text(r[0], 170, 21 + i * 19, "#9aa4b5", 11.5, "right");
      text(r[1], 18, 21 + i * 19, "#f1f5f9", 12, "left", true);
    });
  }

  function load() {
    var q = "?_=" + Date.now();
    var get = function (f) { return fetch("data/" + f + q).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }); };
    Promise.all([get("gamma.json"), get("candles_5m.json")]).then(function (a) {
      if (a[0]) G = a[0];
      if (a[1]) BARS = a[1].bars;
      var st = $("mapSt");
      if (!G || G.empty) { st.textContent = "بانتظار رسالة الجاما"; return; }
      var m = Math.max(0, Math.round((Date.now() / 1000 - G.updated) / 60));
      st.textContent = "قبل " + (m < 90 ? m + " د" : Math.round(m / 60) + " س") + (m > 60 ? " ⚠️ قديمة" : "");
      draw();
    });
  }
  load(); setInterval(load, 60000); setInterval(draw, 5000); window.addEventListener("resize", draw);
})();
