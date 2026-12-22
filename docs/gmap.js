/* شارت الجاما: نفس الشارت الرئيسي (فريمات، بث لحظي، عدّاد الشمعة) وعليه مستويات الجاما فقط.
   كل الخطوط والأسماء يرسمها الشارت نفسه على السعر بالضبط، بدون أي طبقة مرسومة فوقه. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var L = window.Lib;
  var CALL = ["#ff6a4d", "#f57a3d", "#ea8a2e", "#d99524", "#c9a01e"], PUT = ["#16e0cf", "#1ccdbd", "#22bbad", "#29ab9f", "#309c92"];
  var VIEW = { "5m": 160, "15m": 130, "1h": 110, "4h": 100, "1d": 120 };
  var S = { tf: "5m", bars: [], G: null, stamp: null, levels: [], lines: [], show: true, walls: true, all: false, chart: null, liveAt: 0, req: 0, moved: false };
  try { var t0 = localStorage.getItem("gmtf"); if (VIEW[t0]) S.tf = t0; } catch (e) { /* تجاهل */ }
  var fmt = function (n) { return Math.round(n).toLocaleString("en-US"); };
  var mn = function (v) { return (Math.abs(v) >= 999.5e6 ? (Math.abs(v) / 1e9).toFixed(1) + "B" : (Math.abs(v) / 1e6).toFixed(0) + "M"); };

  function build() {
    var LW = window.LightweightCharts;
    if (S.chart) return true;
    if (!LW || !$("gmChart")) return false;
    S.chart = LW.createChart($("gmChart"), {
      autoSize: true,
      layout: { background: { type: "solid", color: "#0e1626" }, textColor: "#94a3b8", fontSize: 12 },
      grid: { vertLines: { color: "#18233a" }, horzLines: { color: "#18233a" } },
      crosshair: { mode: 0 },
      rightPriceScale: { borderColor: "#1f2a3d", scaleMargins: { top: 0.08, bottom: 0.08 }, autoScale: true },
      timeScale: { borderColor: "#1f2a3d", timeVisible: true, secondsVisible: false, rightOffset: 14,
        tickMarkFormatter: function (t, type) { var x = L.ny(t); return type < 3 ? x.mo + "/" + x.d : L.hm(t); } },
      localization: { timeFormatter: function (t) { return L.hm(t, true) + " (NY)"; }, priceFormatter: function (p) { return L.fmt(p, 2); } },
      kineticScroll: { mouse: true, touch: true },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: true },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: { time: true, price: true }, axisDoubleClickReset: { time: true, price: true } }
    });
    S.candle = S.chart.addCandlestickSeries({ upColor: "#10b981", downColor: "#ef4444", borderVisible: false, wickUpColor: "#10b981",
      wickDownColor: "#ef4444", priceLineStyle: 3,
      autoscaleInfoProvider: function (base) {          // المقياس: الشموع + الجدران وصفر الجاما + المستويات القريبة (أو الكل مع ↕)
        var r = base();
        if (!r || !S.bars.length) return r;
        var last = S.bars[S.bars.length - 1].close;
        S.levels.forEach(function (x) {
          if (S.all || Math.abs(x.price - last) <= last * (x.main ? 0.008 : 0.002)) {
            r.priceRange.minValue = Math.min(r.priceRange.minValue, x.price);
            r.priceRange.maxValue = Math.max(r.priceRange.maxValue, x.price);
          }
        });
        return r;
      } });
    var step = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, lineType: 1, lineWidth: 2, lineStyle: 0,
      autoscaleInfoProvider: function () { return null; } };
    S.cw = S.chart.addLineSeries(Object.assign({ color: CALL[0] }, step));
    S.pw = S.chart.addLineSeries(Object.assign({ color: PUT[0] }, step));
    S.chart.subscribeCrosshairMove(function (p) { legend(p && p.seriesData && p.seriesData.get(S.candle)); });
    return true;
  }
  function legend(d) {
    d = d || S.bars[S.bars.length - 1];
    $("gmLeg").textContent = d ? "O " + L.fmt(d.open) + "  H " + L.fmt(d.high) + "  L " + L.fmt(d.low) + "  C " + L.fmt(d.close) : "";
  }

  /* ───── مستويات الجاما: سعر واحد = خط واحد، وأسماؤه مجموعة ───── */
  function collect(G) {
    var by = {}, out = [];
    function add(price, name, color, main, val) {
      if (!price) return;
      var k = price.toFixed(1), x = by[k];
      if (!x) { x = by[k] = { price: price, names: [], color: color, main: main, val: val }; out.push(x); }
      x.names.push(name); x.main = x.main || main;
    }
    add(G.call_wall, "جدار الكول", CALL[0], true);
    add(G.put_wall, "جدار البوت", PUT[0], true);
    add(G.zg, "صفر الجاما", "#aab2c0", true);
    add(G.magnet, "🧲 المغناطيس", "#facc15", false);
    (G.top_c || []).forEach(function (r, i) { add(r[0], "C" + (i + 1), CALL[i], false, r[1]); });
    (G.top_p || []).forEach(function (r, i) { add(r[0], "P" + (i + 1), PUT[i], false, r[1]); });
    return out.sort(function (a, b) { return b.price - a.price; });
  }
  function drawLevels() {
    if (!S.chart || !S.G || S.G.empty) return;
    S.lines.forEach(function (l) { S.candle.removePriceLine(l); }); S.lines = [];
    S.levels = collect(S.G);
    S.levels.forEach(function (x) {
      if (!S.show && !x.main) return;
      S.lines.push(S.candle.createPriceLine({ price: x.price, color: x.color, lineWidth: x.main ? 2 : 1, lineStyle: x.main ? 0 : 2,
        axisLabelVisible: true, title: x.names.slice(0, 2).join(" · ") }));
    });
    $("gmChips").innerHTML = S.levels.map(function (x) {
      var v = [].concat(S.G.top_c || [], S.G.top_p || []).filter(function (r) { return r[0] === x.price; })
        .map(function (r) { return (r[1] > 0 ? "+" : "−") + mn(r[1]); }).join(" ");
      return "<span class='lc'><i style='background:" + x.color + "'></i><span>" + x.names.join(" · ") + (v ? " <small dir='ltr'>" + v + "</small>" : "") +
        "</span><b>" + fmt(x.price) + "</b></span>";
    }).join("");
    info();
  }
  function info() {
    var G = S.G, last = S.bars[S.bars.length - 1];
    if (!G || G.empty || !last) return;
    var pct = function (w) { if (!w) return "—"; var v = (w - last.close) / last.close * 100; return (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(2) + "%"; };
    $("gmInfo").innerHTML = [["بُعد الكول", pct(G.call_wall)], ["بُعد البوت", pct(G.put_wall)],
      ["الممر", G.call_wall && G.put_wall ? Math.round(G.call_wall - G.put_wall) + " نقطة" : "—"]]
      .map(function (r) { return "<div><span>" + r[0] + "</span><b>" + r[1] + "</b></div>"; }).join("");
  }
  /* خطوط الجدران المتدرجة: من أول قراءة محفوظة (قبلها ما عندنا بيانات فما نرسم شي) */
  function drawWalls() {
    if (!S.chart) return;
    var G = S.G, h = (G && G.history) || [], on = S.walls && S.tf !== "1d" && h.length;
    [["cw", S.cw], ["pw", S.pw]].forEach(function (w) {
      if (!on) { w[1].setData([]); return; }
      var j = -1, span = { "5m": 300, "15m": 900, "1h": 3600, "4h": 14400 }[S.tf];
      w[1].setData(S.bars.map(function (b) {
        while (j + 1 < h.length && h[j + 1].t < b.time + span) j++;
        return j >= 0 && h[j][w[0]] ? { time: b.time, value: h[j][w[0]] } : { time: b.time };
      }));
    });
  }

  /* ───── الشموع ───── */
  function getJSON(f) { return fetch("data/" + f + "?_=" + Date.now()).then(function (r) { if (!r.ok) throw new Error(f); return r.json(); }); }
  function loadCandles(reset) {
    var tf = S.tf, req = ++S.req;
    return getJSON("candles_" + tf + ".json").then(function (d) {
      if (req !== S.req) return;
      var m = {};
      d.bars.forEach(function (r) { m[r[0]] = { time: r[0], open: r[1], high: r[2], low: r[3], close: r[4] }; });
      if (!reset) S.bars.forEach(function (b) { if (!m[b.time] || S.liveAt) m[b.time] = b; });    // اللحظي له الأولوية على اللقطة
      S.bars = Object.keys(m).map(Number).sort(function (a, b) { return a - b; }).map(function (t) { return m[t]; });
      var range = !reset && S.chart.timeScale().getVisibleLogicalRange();
      S.snapLast = d.bars.length ? d.bars[d.bars.length - 1][0] : 0;
      if (window.__fill5) S.bars = L.fill(S.bars, S.tf, window.__fill5, S.snapLast);
      S.candle.setData(S.bars); drawWalls(); info(); legend();
      if (range) S.chart.timeScale().setVisibleLogicalRange(range); else initialView();
    }).catch(function () { /* تبقى آخر بيانات */ });
  }
  function initialView() {
    var n = S.bars.length;
    S.chart.priceScale("right").applyOptions({ autoScale: true });
    S.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - VIEW[S.tf]), to: n + 14 });
  }
  function loadGamma() {
    return getJSON("gamma.json").then(function (g) {
      if (g.empty) { $("mapSt").textContent = "بانتظار رسالة الجاما"; return; }
      var m = Math.max(0, Math.round((Date.now() / 1000 - g.updated) / 60));
      $("mapSt").textContent = "الجاما قبل " + (m < 90 ? m + " د" : Math.round(m / 60) + " س") + (m > 60 ? " ⚠️ قديمة" : "");
      if (g.updated !== S.stamp) { S.G = g; S.stamp = g.updated; drawLevels(); drawWalls(); }
    }).catch(function () { });
  }
  window.addEventListener("live5", function (e) {          // نفس البث اللحظي للشارت الرئيسي
    if (!S.chart || !S.bars.length) return;
    var n = S.bars.length, b = L.merge(S.bars, S.tf, e.detail);
    if (!b) return;
    S.liveAt = Date.now();
    if (b.time >= S.bars[S.bars.length - 1].time) S.candle.update({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close });
    if (S.bars.length !== n) drawWalls();
    info(); legend();
  });

  window.addEventListener("fill5", function (e) {          // تعبئة الفجوة بعد الرجوع للصفحة
    if (!S.chart || !S.bars.length) return;
    var n = S.bars.length, range = S.chart.timeScale().getVisibleLogicalRange(), atEnd = range && range.to >= n - 2;
    S.bars = L.fill(S.bars, S.tf, e.detail, S.snapLast);
    S.liveAt = Date.now();
    S.candle.setData(S.bars); drawWalls(); info(); legend();
    var add = S.bars.length - n;
    if (range) S.chart.timeScale().setVisibleLogicalRange(atEnd ? { from: range.from + add, to: range.to + add } : range);
  });

  /* عدّاد الشمعة تحت آخر سعر + حالة البث */
  function timer() {
    var el = $("gmTimer"), now = Date.now() / 1000, last = S.bars[S.bars.length - 1], on = Date.now() - S.liveAt < 20000;
    $("gmLive").textContent = on ? "● لحظي" : "○ آخر لقطة"; $("gmLive").className = on ? "on" : "";
    if (!S.chart || !last) return;
    var end = L.nextClose(S.tf, now), y = S.candle.priceToCoordinate(last.close), h = $("gmChart").clientHeight;
    if (end === null || y === null || y < 14 || y > h - 40) { el.style.display = "none"; return; }
    el.style.display = "block"; el.textContent = L.clockText(end - now);
    el.style.top = Math.round(y + 11) + "px"; el.style.width = (S.chart.priceScale("right").width() || 56) + "px";
    el.style.background = last.close >= last.open ? "#10b981" : "#ef4444";
  }

  function setTF(tf) {
    S.tf = tf; try { localStorage.setItem("gmtf", tf); } catch (e) { /* تجاهل */ }
    [].forEach.call($("gmTfs").children, function (b) { b.classList.toggle("on", b.dataset.tf === tf); });
    S.bars = []; S.cw.setData([]); S.pw.setData([]); S.candle.setData([]);
    loadCandles(true);
  }
  function zoom(f) {
    var ts = S.chart.timeScale(), r = ts.getVisibleLogicalRange(); if (!r) return;
    ts.setVisibleLogicalRange({ from: r.to - (r.to - r.from) * f, to: r.to });
  }
  function rescale() { S.chart.priceScale("right").applyOptions({ autoScale: true }); }
  function start() {
    if (!build()) { setTimeout(start, 500); return; }
    $("gmTfs").onclick = function (e) { var tf = e.target.dataset.tf; if (tf && tf !== S.tf) setTF(tf); };
    $("gmIn").onclick = function () { zoom(0.7); };
    $("gmOut").onclick = function () { zoom(1.4); };
    $("gmFit").onclick = initialView;
    $("gmFull").onclick = function () {
      var on = $("gmWrap").classList.toggle("full"); document.body.classList.toggle("gmfull", on);
      this.textContent = on ? "✕" : "⤢";
    };
    $("gmBars").onclick = function () { S.show = !S.show; this.classList.toggle("on", S.show); drawLevels(); rescale(); };
    $("gmWalls").onclick = function () { S.walls = !S.walls; this.classList.toggle("on", S.walls); drawWalls(); };
    $("gmAll").onclick = function () { S.all = !S.all; this.classList.toggle("on", S.all); rescale(); };
    setTF(S.tf); loadGamma();
    setInterval(function () { loadGamma(); loadCandles(false); }, 60000);
    setInterval(timer, 1000);
    window.__gmap = S;                                     // لفحص الشارت آلياً
  }
  start();
})();
