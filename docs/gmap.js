/* خريطة الجاما الحية: شارت تفاعلي (شموع 5 دقائق لحظية + جدار الكول والبوت المتدرج + صفر الجاما)
   وفوقه طبقة C1-C5 و P1-P5 والمغناطيس وصندوق الأرقام، تتحرك مع التكبير والسحب. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var G = null, BARS = [], chart, candle, sCall, sPut, sCallOld, sPutOld, zeroLine, rows = [], sig = "", showBars = true, fitted = false, lastPx = null;
  var CALL = ["#f0563b", "#e8662f", "#dc7724", "#c9821a", "#b98a14"], PUT = ["#10d0c0", "#14bcae", "#17aa9e", "#1b998f", "#1f8a82"];
  var FONT = 'system-ui,-apple-system,"Noto Sans Arabic",Tahoma,sans-serif';
  var fmt = function (n) { return Math.round(n).toLocaleString("en-US"); };
  var hm = function (t) { return window.Lib.hm(t); };

  function build() {
    var LW = window.LightweightCharts;
    if (chart || !LW || !$("gmChart")) return !!chart;
    chart = LW.createChart($("gmChart"), {
      autoSize: true,
      layout: { background: { type: "solid", color: "#0b0f17" }, textColor: "#8b93a3", fontSize: 11 },
      grid: { vertLines: { color: "#131926" }, horzLines: { color: "#161c28" } },
      crosshair: { mode: 0 },
      rightPriceScale: { borderColor: "#1f2a3d", scaleMargins: { top: 0.24, bottom: 0.08 } },
      timeScale: { borderColor: "#1f2a3d", timeVisible: true, secondsVisible: false, rightOffset: 22, barSpacing: 5.5,
        tickMarkFormatter: function (t, type) { var x = window.Lib.ny(t); return type < 3 ? x.mo + "/" + x.d : hm(t); } },
      localization: { timeFormatter: function (t) { return hm(t) + " NY"; } },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true }
    });
    var quiet = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, lineType: 1 };
    var line = function (color, width, style) { return chart.addLineSeries(Object.assign({ color: color, lineWidth: width, lineStyle: style }, quiet)); };
    sCallOld = line("#f4603f", 2, 1); sPutOld = line("#12d2c2", 2, 1);
    sCall = line("#f4603f", 3, 0); sPut = line("#12d2c2", 3, 0);
    candle = chart.addCandlestickSeries({ upColor: "#26a671", downColor: "#e0524c", borderVisible: false,
      wickUpColor: "#26a671", wickDownColor: "#e0524c", priceLineStyle: 3 });
    chart.subscribeCrosshairMove(function (p) {
      var d = p && p.time && p.seriesData.get(candle);
      if (!d) { $("gmLeg").textContent = ""; return; }
      var c = p.seriesData.get(sCall) || p.seriesData.get(sCallOld), q = p.seriesData.get(sPut) || p.seriesData.get(sPutOld);
      $("gmLeg").textContent = hm(p.time) + " | فتح " + d.open.toFixed(1) + " • أعلى " + d.high.toFixed(1) + " • أدنى " + d.low.toFixed(1) +
        " • إغلاق " + d.close.toFixed(1) + (c && c.value ? " | كول " + fmt(c.value) : "") + (q && q.value ? " • بوت " + fmt(q.value) : "");
    });
    chart.subscribeClick(function (p) {                     // لمس عمود يعرض قيمة الجاما
      if (!p.point || !showBars || p.point.x < $("gmap").clientWidth - 110) return;
      var hit = null;
      rows.forEach(function (r) { if (Math.abs(r.y - p.point.y) <= 10 && (!hit || Math.abs(r.y - p.point.y) < Math.abs(hit.y - p.point.y))) hit = r; });
      if (hit) $("gmLeg").textContent = hit.tag + " | سترايك " + fmt(hit.k) + " | جاما " + (Math.abs(hit.v) / 1e6).toFixed(0) + "M";
    });
    requestAnimationFrame(frame);
    return true;
  }

  function hist() { return G.history && G.history.length ? G.history : [{ t: G.updated, cw: G.call_wall, pw: G.put_wall }]; }
  function setWalls() {
    if (!chart || !G || G.empty || !BARS.length) return;
    var h = hist();
    [["cw", sCall, sCallOld], ["pw", sPut, sPutOld]].forEach(function (w) {
      var key = w[0], j = -1, early = null, solid = [], old = [];
      h.some(function (x) { if (x[key]) { early = x[key]; return true; } return false; });
      BARS.forEach(function (b) {
        while (j + 1 < h.length && h[j + 1].t <= b.time + 300) j++;
        var v = j >= 0 ? h[j][key] : null;
        solid.push(v ? { time: b.time, value: v } : { time: b.time });
        old.push(j < 0 && early ? { time: b.time, value: early } : { time: b.time });     // قبل أول قراءة: خط منقط
      });
      w[1].setData(solid); w[2].setData(old);
    });
    if (zeroLine) { candle.removePriceLine(zeroLine); zeroLine = null; }
    if (G.zg) zeroLine = candle.createPriceLine({ price: G.zg, color: "#8b93a3", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "" });
    sig = "";
  }
  function setBars(list) {
    if (!chart || !list.length) return;
    BARS = list; candle.setData(BARS); setWalls();
    if (!fitted) { fitted = true; chart.timeScale().scrollToRealTime(); }
  }

  /* دمج الشموع: لقطة اللوحة + اللحظي من Hyperliquid */
  function merge(list) {
    var m = {}; BARS.forEach(function (b) { m[b.time] = b; }); list.forEach(function (b) { m[b.time] = b; });
    return Object.keys(m).map(Number).sort(function (a, b) { return a - b; }).map(function (t) { return m[t]; });
  }
  function live() {
    if (!chart || !window.liveFive) return;
    var from = BARS.length ? BARS[BARS.length - 1].time - 3600 : Date.now() / 1000 - 12 * 3600;
    window.liveFive(Math.max(from, Date.now() / 1000 - 86400)).then(function (a) {
      if (!a.length) return;
      var r = chart.timeScale().getVisibleLogicalRange(), had = fitted;
      setBars(merge(a));
      if (had && r && r.to < BARS.length - 8) chart.timeScale().setVisibleLogicalRange(r);      // لا نقفز لو كنت تتصفح الماضي
      var fresh = Date.now() / 1000 - a[a.length - 1].time < 600;
      $("gmLive").textContent = fresh ? "● لحظي" : "○ متوقف"; $("gmLive").className = fresh ? "on" : "";
    }).catch(function () { $("gmLive").textContent = "○ آخر لقطة"; $("gmLive").className = ""; });
  }
  function tick() {                                        // آخر سعر يتحرك داخل الشمعة
    if (!chart || !BARS.length) return;
    var p = parseFloat((($("px") || {}).textContent || "").replace(/,/g, ""));
    if (!isFinite(p) || p === lastPx) return;
    var first = lastPx === null; lastPx = p;
    var b = BARS[BARS.length - 1], t = Math.floor(Date.now() / 300000) * 300;
    if (first || t < b.time || t - b.time > 600) return;
    if (t > b.time) { BARS.push({ time: t, open: p, high: p, low: p, close: p }); candle.update(BARS[BARS.length - 1]); setWalls(); return; }
    b.close = p; b.high = Math.max(b.high, p); b.low = Math.min(b.low, p); candle.update(b);
  }

  /* ───── الطبقة فوق الشارت ───── */
  function frame() {
    requestAnimationFrame(frame);
    if (!G || G.empty || !BARS.length) return;
    var box = $("gmap").parentNode, W = box.clientWidth - chart.priceScale("right").width(), H = $("gmChart").clientHeight - 26;
    var last = BARS[BARS.length - 1], lx = chart.timeScale().timeToCoordinate(last.time);
    var s = [W, H, candle.priceToCoordinate(G.call_wall), candle.priceToCoordinate(G.put_wall), candle.priceToCoordinate(last.close),
      lx, G.updated, showBars].join("|");
    if (s === sig) return; sig = s;
    draw(W, H, last, lx);
  }
  function draw(W, H, last, lx) {
    var cv = $("gmap"), dpr = window.devicePixelRatio || 1;
    if (W <= 0 || H <= 0) return;
    cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + "px"; cv.style.height = H + "px";
    var x = cv.getContext("2d"); x.scale(dpr, dpr);
    function text(t, px, py, col, size, align, bold) {
      x.fillStyle = col; x.font = (bold ? "700 " : "400 ") + size + "px " + FONT; x.textAlign = align || "center";
      x.textBaseline = "middle"; x.direction = /[\u0600-\u06FF]/.test(t) ? "rtl" : "ltr"; x.fillText(t, px, py);
    }
    var Y = function (p) { return candle.priceToCoordinate(p); };
    var price = last.close, y;
    if (G.zg && (y = Y(G.zg)) !== null && y > 0 && y < H) text("صفر الجاما " + fmt(G.zg), 52, y - 9, "#aab2c0", 11);
    [[G.call_wall, "#f4603f", "جدار الكول", -11], [G.put_wall, "#12d2c2", "جدار البوت", 12]].forEach(function (w) {
      if (!w[0] || (y = Y(w[0])) === null || y < 0 || y > H) return;
      text(w[2] + " " + fmt(w[0]), W * 0.4, y + w[3], w[1], 12.5, "center", true);
    });

    rows = [];
    if (showBars) {
      var collect = function (list, cols, tag) {
        var mx = Math.max.apply(null, (list || []).map(function (r) { return Math.abs(r[1]); }).concat([1]));
        (list || []).forEach(function (r, i) {
          var py = Y(r[0]); if (py === null) return;
          rows.push({ k: r[0], v: r[1], y: py, tail: Math.abs(r[1]) / mx, col: cols[i], tag: tag + (i + 1) });
        });
      };
      collect(G.top_c, CALL, "C"); collect(G.top_p, PUT, "P");
      rows.sort(function (a, b) { return a.y - b.y; });
      var i, yMin = 66, yMax = H - 10;
      for (i = 0; i < rows.length; i++) rows[i].y = Math.max(rows[i].y, i ? rows[i - 1].y + 15 : yMin);
      for (i = rows.length - 1; i >= 0; i--) rows[i].y = Math.min(rows[i].y, i < rows.length - 1 ? rows[i + 1].y - 15 : yMax);
      var bx = W - 58, bw = 36;
      rows.forEach(function (r) {
        var len = 6 + r.tail * 24;
        x.strokeStyle = "#3a4356"; x.lineWidth = 1; x.beginPath(); x.moveTo(bx - len - 10, r.y); x.lineTo(bx - len, r.y); x.stroke();
        x.globalAlpha = 0.45; x.fillStyle = r.col; x.fillRect(bx - len, r.y - 3.5, len, 7); x.globalAlpha = 1;
        x.fillRect(bx, r.y - 7, bw, 14);
        text(fmt(r.k), bx + bw / 2, r.y + 0.5, "#05080d", 10, "center", true);
        text(r.tag, W - 11, r.y + 0.5, "#c6ccd8", 11);
      });
    }

    if (G.magnet && lx !== null && (y = Y(G.magnet)) !== null && y > 20 && y < H - 24) {
      var mx = Math.min(lx + 26, W - 110);
      if (mx > 34) {
        x.shadowColor = "#facc15"; x.shadowBlur = 12; x.fillStyle = "#facc15";
        x.beginPath(); x.arc(mx, y - 13, 7, Math.PI * 0.85, Math.PI * 0.15); x.lineTo(mx, y); x.closePath(); x.fill();
        x.shadowBlur = 0; x.fillStyle = "#0b0f17"; x.beginPath(); x.arc(mx, y - 14, 2.6, 0, 7); x.fill();
        x.fillStyle = "#2a2410ee"; x.fillRect(mx - 30, y + 5, 60, 18);
        x.strokeStyle = "#facc15"; x.lineWidth = 1; x.strokeRect(mx - 30, y + 5, 60, 18);
        text("المغناطيس", mx, y + 14, "#fde68a", 11, "center", true);
      }
    }

    var pct = function (w) { if (!w) return "—"; var v = (w - price) / price * 100; return (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(2) + "%"; };
    var move = "ثابتة", h = hist();
    for (var k = h.length - 2; k >= 0; k--) {
      var d = (G.call_wall - h[k].cw) || (G.put_wall - h[k].pw);
      if (d) { move = d > 0 ? "صعدت ▲" : "نزلت ▼"; break; }
    }
    var info = [["بُعد الكول", pct(G.call_wall)], ["بُعد البوت", pct(G.put_wall)],
      ["الممر", G.call_wall && G.put_wall ? Math.round(G.call_wall - G.put_wall) + " نقطة" : "—"], ["تحرك الجدران", move]];
    x.fillStyle = "#151b27d9"; x.strokeStyle = "#2b3446"; x.lineWidth = 1;
    x.beginPath(); if (x.roundRect) x.roundRect(8, 8, 156, 76, 8); else x.rect(8, 8, 156, 76); x.fill(); x.stroke();
    info.forEach(function (r, i) {
      text(r[0], 156, 19 + i * 18, "#9aa4b5", 11, "right");
      text(r[1], 16, 19 + i * 18, "#f1f5f9", 11.5, "left", true);
    });
  }

  function load() {
    if (!build()) { setTimeout(load, 1000); return; }
    var q = "?_=" + Date.now();
    var get = function (f) { return fetch("data/" + f + q).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }); };
    Promise.all([get("gamma.json"), get("candles_5m.json")]).then(function (a) {
      if (a[0]) G = a[0];
      var snap = a[1] ? a[1].bars.map(function (r) { return { time: r[0], open: r[1], high: r[2], low: r[3], close: r[4] }; }) : [];
      var st = $("mapSt");
      if (snap.length) {
        var have = {}; BARS.forEach(function (b) { have[b.time] = 1; });
        setBars(merge(snap.filter(function (b) { return !have[b.time]; })));     // اللحظي الموجود له الأولوية على اللقطة
      }
      if (!G || G.empty) { st.textContent = "بانتظار رسالة الجاما"; return; }
      var m = Math.max(0, Math.round((Date.now() / 1000 - G.updated) / 60));
      st.textContent = "الجاما قبل " + (m < 90 ? m + " د" : Math.round(m / 60) + " س") + (m > 60 ? " ⚠️ قديمة" : "");
      sig = ""; live();
    });
  }

  function zoom(f) {
    var ts = chart.timeScale(), r = ts.getVisibleLogicalRange(); if (!r) return;
    var w = (r.to - r.from) * f; ts.setVisibleLogicalRange({ from: r.to - w, to: r.to });
  }
  $("gmIn").onclick = function () { if (chart) zoom(0.7); };
  $("gmOut").onclick = function () { if (chart) zoom(1.4); };
  $("gmFit").onclick = function () {
    if (!chart) return;
    chart.priceScale("right").applyOptions({ autoScale: true });
    chart.timeScale().applyOptions({ barSpacing: 5.5, rightOffset: 22 }); chart.timeScale().scrollToRealTime();
  };
  $("gmBars").onclick = function () { showBars = !showBars; this.classList.toggle("on", showBars); sig = ""; };
  $("gmFull").onclick = function () {
    var on = $("gmapBox").classList.toggle("full"); document.body.classList.toggle("gmfull", on);
    this.textContent = on ? "✕" : "⤢";
    if (chart) chart.applyOptions({ handleScroll: { vertTouchDrag: on } });
    sig = "";
  };
  load(); setInterval(load, 60000); setInterval(live, 10000); setInterval(tick, 1000);
})();
