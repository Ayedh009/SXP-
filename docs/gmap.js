/* خريطة الجاما الحية: شارت تفاعلي. الخطوط يرسمها الشارت نفسه على السعر بالضبط،
   والأرقام عناصر نصية (واضحة وخفيفة) تتحرك معها. البث اللحظي نفس بث الشارت الرئيسي (حدث live5). */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var G = null, BARS = [], chart, candle, sCall, sPut, sCallOld, sPutOld, lines = [], tags = [], names = [], magnet, sig = "",
    showBars = true, showAll = false, fitted = false, liveAt = 0;
  var CALL = ["#ff6a4d", "#f57a3d", "#ea8a2e", "#d99524", "#c9a01e"], PUT = ["#16e0cf", "#1ccdbd", "#22bbad", "#29ab9f", "#309c92"];
  var fmt = function (n) { return Math.round(n).toLocaleString("en-US"); };
  var hm = function (t) { return window.Lib.hm(t); };

  function build() {
    var LW = window.LightweightCharts;
    if (chart || !LW || !$("gmChart")) return !!chart;
    chart = LW.createChart($("gmChart"), {
      autoSize: true,
      layout: { background: { type: "solid", color: "#0b0f17" }, textColor: "#cbd5e1", fontSize: 12 },
      grid: { vertLines: { color: "#131926" }, horzLines: { color: "#161c28" } },
      crosshair: { mode: 0 },
      rightPriceScale: { borderColor: "#1f2a3d", scaleMargins: { top: 0.22, bottom: 0.08 } },
      timeScale: { borderColor: "#1f2a3d", timeVisible: true, secondsVisible: false, rightOffset: 22, barSpacing: 5.5,
        tickMarkFormatter: function (t, type) { var x = window.Lib.ny(t); return type < 3 ? x.mo + "/" + x.d : hm(t); } },
      localization: { timeFormatter: function (t) { return hm(t) + " NY"; } },
      kineticScroll: { touch: true, mouse: false },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true }
    });
    var quiet = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, lineType: 1 };
    var line = function (color, width, style) { return chart.addLineSeries(Object.assign({ color: color, lineWidth: width, lineStyle: style }, quiet)); };
    sCallOld = line("#ff6a4d", 1, 1); sPutOld = line("#16e0cf", 1, 1);
    sCall = line("#ff6a4d", 3, 0); sPut = line("#16e0cf", 3, 0);
    candle = chart.addCandlestickSeries({ upColor: "#26a671", downColor: "#e0524c", borderVisible: false,
      wickUpColor: "#26a671", wickDownColor: "#e0524c", priceLineStyle: 3,
      autoscaleInfoProvider: function (base) {             // زر ↕ يوسع المقياس ليشمل كل السترايكات
        var r = base();
        if (!showAll || !r || !G) return r;
        (G.top_c || []).concat(G.top_p || []).forEach(function (s) {
          r.priceRange.minValue = Math.min(r.priceRange.minValue, s[0]); r.priceRange.maxValue = Math.max(r.priceRange.maxValue, s[0]);
        });
        return r;
      } });
    chart.subscribeCrosshairMove(function (p) {
      var d = p && p.time && p.seriesData.get(candle);
      if (!d) { $("gmLeg").textContent = ""; return; }
      $("gmLeg").textContent = hm(p.time) + " | فتح " + d.open.toFixed(1) + " • أعلى " + d.high.toFixed(1) + " • أدنى " + d.low.toFixed(1) + " • إغلاق " + d.close.toFixed(1);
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
    sig = "";
  }

  /* خط لكل سترايك على سعره بالضبط + رقمه */
  function el(cls, html) { var d = document.createElement("div"); d.className = cls; if (html) d.innerHTML = html; $("gmLayer").appendChild(d); return d; }
  function setLevels() {
    if (!chart || !G || G.empty) return;
    lines.forEach(function (l) { candle.removePriceLine(l); }); lines = []; tags = []; names = [];
    $("gmLayer").innerHTML = "";
    var add = function (price, color, width, style, axis) {
      lines.push(candle.createPriceLine({ price: price, color: color, lineWidth: width, lineStyle: style, axisLabelVisible: axis, title: "" }));
    };
    [[G.top_c, CALL, "C"], [G.top_p, PUT, "P"]].forEach(function (side) {
      var mx = Math.max.apply(null, (side[0] || []).map(function (r) { return Math.abs(r[1]); }).concat([1]));
      (side[0] || []).forEach(function (r, i) {
        var tag = side[2] + (i + 1);
        add(r[0], side[1][i] + "66", 1, 2, false);
        tags.push({ k: r[0], tag: tag, el: el("gmTag", "<i style='width:" + Math.round(5 + Math.abs(r[1]) / mx * 22) + "px;background:" + side[1][i] +
          "'></i><b style='background:" + side[1][i] + "'>" + fmt(r[0]) + "</b><s>" + tag + "</s>") });
        tags[tags.length - 1].el.onclick = function () { $("gmLeg").textContent = tag + " | سترايك " + fmt(r[0]) + " | جاما " + (Math.abs(r[1]) / 1e6).toFixed(0) + "M"; };
      });
    });
    [[G.call_wall, "#ff6a4d", "جدار الكول", -19, 3], [G.put_wall, "#16e0cf", "جدار البوت", 3, 3], [G.zg, "#aab2c0", "صفر الجاما", -19, 1]].forEach(function (w) {
      if (!w[0]) return;
      var n = el("gmName", w[2] + " " + fmt(w[0])); n.style.color = w[1];
      names.push({ k: w[0], dy: w[3], el: n });
    });
    if (G.zg) add(G.zg, "#8b93a3", 1, 2, true);
    magnet = G.magnet ? { k: G.magnet, el: el("gmPin", "<span>📍</span><em>المغناطيس</em>") } : null;
    info(); sig = "";
  }
  function info() {
    if (!G || G.empty || !BARS.length) return;
    var price = BARS[BARS.length - 1].close;
    var pct = function (w) { if (!w) return "—"; var v = (w - price) / price * 100; return (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(2) + "%"; };
    var move = "ثابتة", h = hist();
    for (var k = h.length - 2; k >= 0; k--) {
      var d = (G.call_wall - h[k].cw) || (G.put_wall - h[k].pw);
      if (d) { move = d > 0 ? "صعدت ▲" : "نزلت ▼"; break; }
    }
    $("gmInfo").innerHTML = [["بُعد الكول", pct(G.call_wall)], ["بُعد البوت", pct(G.put_wall)],
      ["الممر", G.call_wall && G.put_wall ? Math.round(G.call_wall - G.put_wall) + " نقطة" : "—"], ["تحرك الجدران", move]]
      .map(function (r) { return "<div><span>" + r[0] + "</span><b>" + r[1] + "</b></div>"; }).join("");
  }

  /* تحريك الأرقام مع الشارت (فقط لما يتغير شي) */
  function frame() {
    requestAnimationFrame(frame);
    if (!G || G.empty || !BARS.length) return;
    var H = $("gmChart").clientHeight - chart.timeScale().height(), axis = chart.priceScale("right").width();
    var W = $("gmChart").clientWidth - axis, lx = chart.timeScale().timeToCoordinate(BARS[BARS.length - 1].time);
    var ys = tags.map(function (t) { return candle.priceToCoordinate(t.k); });
    var s = H + "|" + W + "|" + lx + "|" + showBars + "|" + ys.join(",") + "|" + names.map(function (n) { return candle.priceToCoordinate(n.k); }).join(",");
    if (s === sig) return; sig = s;
    var cols = [], above = [], below = [];
    var order = tags.map(function (t, i) { return { t: t, y: ys[i] }; }).sort(function (a, b) { return a.y - b.y; });
    order.forEach(function (o) {
      var t = o.t, y = o.y, out = y === null || y < 9 || y > H - 8;
      if (out && showBars && y !== null) (y < 9 ? above : below).push(t.tag + " " + fmt(t.k));
      if (out || !showBars) { t.el.style.display = "none"; return; }
      var c = 0; while (cols[c] !== undefined && y - cols[c] < 17) c++;      // المتقاربة تصير جنب بعض وكل رقم يبقى على خطه
      cols[c] = y;
      t.el.style.display = ""; t.el.style.transform = "translate3d(0," + (y - 8) + "px,0)"; t.el.style.right = (axis + 2 + c * 92) + "px";
    });
    $("gmUp").textContent = above.length ? "▲ " + above.join(" • ") : "";
    $("gmDown").textContent = below.length ? "▼ " + below.join(" • ") : "";
    $("gmDown").style.bottom = (chart.timeScale().height() + 2) + "px";
    names.forEach(function (n) {
      var y = candle.priceToCoordinate(n.k), out = y === null || y < 4 || y > H - 4;
      n.el.style.display = out ? "none" : "";
      if (!out) n.el.style.transform = "translate3d(0," + (y + n.dy) + "px,0)";
    });
    if (magnet) {
      var y = candle.priceToCoordinate(magnet.k), x = lx === null ? null : Math.min(lx + 30, W - 140);
      var hide = y === null || x === null || x < 30 || y < 24 || y > H - 22;
      magnet.el.style.display = hide ? "none" : "";
      if (!hide) magnet.el.style.transform = "translate3d(" + Math.round(x - 36) + "px," + Math.round(y - 22) + "px,0)";
    }
  }

  /* ───── البيانات ───── */
  function setBars(list) {
    if (!chart || !list.length) return;
    BARS = list; candle.setData(BARS); setWalls(); info();
    if (!fitted) { fitted = true; chart.timeScale().scrollToRealTime(); }
  }
  function push(b) {                                        // تحديث شمعة واحدة بدون إعادة رسم الكل
    if (!chart || !BARS.length) return;
    var last = BARS[BARS.length - 1];
    if (b.time < last.time) return;
    var x = { time: b.time, open: b.open, high: b.high, low: b.low, close: b.close };
    if (b.time === last.time) BARS[BARS.length - 1] = x; else BARS.push(x);
    candle.update(x);
    if (b.time > last.time) setWalls();
    info();
  }
  window.addEventListener("live5", function (e) {
    liveAt = Date.now(); push(e.detail);
    $("gmLive").textContent = "● لحظي"; $("gmLive").className = "on";
  });
  function idle() {
    if (Date.now() - liveAt < 20000) return;
    $("gmLive").textContent = "○ آخر لقطة"; $("gmLive").className = "";
  }

  var gStamp = null;
  function load() {
    if (!build()) { setTimeout(load, 1000); return; }
    var q = "?_=" + Date.now();
    var get = function (f) { return fetch("data/" + f + q).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }); };
    Promise.all([get("gamma.json"), get("candles_5m.json")]).then(function (a) {
      var fresh = false;
      if (a[0] && a[0].updated !== gStamp) { G = a[0]; gStamp = G.updated; fresh = true; }
      var m = {}, added = false;
      if (a[1]) a[1].bars.forEach(function (r) { m[r[0]] = { time: r[0], open: r[1], high: r[2], low: r[3], close: r[4] }; });
      BARS.forEach(function (b) { m[b.time] = b; });                       // اللحظي الموجود له الأولوية على اللقطة
      var list = Object.keys(m).map(Number).sort(function (x, y) { return x - y; }).map(function (t) { return m[t]; });
      if (list.length !== BARS.length) { added = true; setBars(list); }
      if (!G || G.empty) { $("mapSt").textContent = "بانتظار رسالة الجاما"; return; }
      var age = Math.max(0, Math.round((Date.now() / 1000 - G.updated) / 60));
      $("mapSt").textContent = "الجاما قبل " + (age < 90 ? age + " د" : Math.round(age / 60) + " س") + (age > 60 ? " ⚠️ قديمة" : "");
      if (fresh) { setLevels(); setWalls(); } else if (added) sig = "";
    });
  }

  function zoom(f) {
    var ts = chart.timeScale(), r = ts.getVisibleLogicalRange(); if (!r) return;
    var w = (r.to - r.from) * f; ts.setVisibleLogicalRange({ from: r.to - w, to: r.to });
  }
  function rescale() { chart.priceScale("right").applyOptions({ autoScale: true }); sig = ""; }
  $("gmIn").onclick = function () { if (chart) zoom(0.7); };
  $("gmOut").onclick = function () { if (chart) zoom(1.4); };
  $("gmFit").onclick = function () {
    if (!chart) return;
    rescale(); chart.timeScale().applyOptions({ barSpacing: 5.5, rightOffset: 22 }); chart.timeScale().scrollToRealTime();
  };
  $("gmAll").onclick = function () { if (!chart) return; showAll = !showAll; this.classList.toggle("on", showAll); rescale(); };
  $("gmBars").onclick = function () { showBars = !showBars; this.classList.toggle("on", showBars); sig = ""; };
  $("gmFull").onclick = function () {
    var on = $("gmWrap").classList.toggle("full"); document.body.classList.toggle("gmfull", on);
    this.textContent = on ? "✕" : "⤢";
    if (chart) chart.applyOptions({ handleScroll: { vertTouchDrag: on } });
    sig = "";
  };
  load(); setInterval(load, 60000); setInterval(idle, 5000);
})();
