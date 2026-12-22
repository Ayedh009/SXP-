/* لوحة تحكم بوت SPX 500: شارت TradingView Lightweight Charts + مخرجات البوت + مصدر لحظي (Yahoo أو Hyperliquid). */
(function () {
  "use strict";
  var C = window.DASH_CONFIG, L = window.Lib, $ = function (id) { return document.getElementById(id); };
  var TF_HL = { "3m": "3m", "5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d" };
  var COL = { "1H": "#22d3ee", "15m": "#f59e0b", "5m": "#a78bfa", "4h": "#34d399", "1d": "#f472b6" };
  var S = {
    tf: new URLSearchParams(location.search).get("tf") || localStorage.getItem("tf") || "15m", chart: null, candle: null, vol: null, proj: null, lines: [], bars: [],
    levels: null, meta: null, snap5: null, offset: null, price: null, prevClose: null, generated: 0,
    show: { levels: true, zones: true, waves: true, proj: true, keys: true, liq: true, ema: true }, src: { kind: "—", name: "—", cls: "", last: 0 },
    ws: null, wsTries: 0, poll: null, want: null, local: [], lastPx: null, sig: ""
  };
  try { var sv = JSON.parse(localStorage.getItem("show2") || "null"); if (sv) Object.assign(S.show, sv); } catch (e) { /* تجاهل */ }

  function note(t, ms) {
    var m = $("msg"); m.textContent = t; m.style.display = t ? "block" : "none";
    clearTimeout(note.t); if (t && ms) note.t = setTimeout(function () { m.style.display = "none"; }, ms);
  }
  function getJSON(url, opt) {
    return fetch(url + (url.indexOf("?") < 0 ? "?" : "&") + "_=" + Date.now(), opt || {}).then(function (r) {
      if (!r.ok) throw new Error(url + " " + r.status); return r.json();
    });
  }
  function ensureLib() {
    return new Promise(function (res, rej) {
      if (window.LightweightCharts) return res();
      var s = document.createElement("script");
      s.src = "https://cdn.jsdelivr.net/npm/lightweight-charts@4.2.3/dist/lightweight-charts.standalone.production.js";
      s.onload = res; s.onerror = function () { rej(new Error("تعذر تحميل مكتبة الشارت")); };
      document.head.appendChild(s);
    });
  }

  /* ───────────── الشارت ───────────── */
  function tickFmt(time, type) {
    var t = L.ny(time), p = function (n) { return (n < 10 ? "0" : "") + n; };
    if (type === 0) return String(t.y);
    if (type === 1) return ["", "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"][t.mo];
    if (type === 2) return String(t.d);
    return p(t.h) + ":" + p(t.mi);
  }
  function build() {
    var LW = window.LightweightCharts;
    var el = $("chart");
    S.chart = LW.createChart(el, {
      autoSize: true,
      layout: { background: { type: "solid", color: "#0e1626" }, textColor: "#94a3b8", fontSize: 12 },
      grid: { vertLines: { color: "#18233a" }, horzLines: { color: "#18233a" } },
      crosshair: { mode: 0 },
      rightPriceScale: { borderColor: "#1f2a3d", scaleMargins: { top: 0.08, bottom: 0.2 }, autoScale: true },
      timeScale: { borderColor: "#1f2a3d", timeVisible: true, secondsVisible: false, rightOffset: 8, tickMarkFormatter: tickFmt },
      localization: { timeFormatter: function (t) { return L.hm(t, true) + " (NY)"; }, priceFormatter: function (p) { return L.fmt(p, 2); } },
      kineticScroll: { mouse: true, touch: true },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: true },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: { time: true, price: true },
        axisDoubleClickReset: { time: true, price: true } }
    });
    S.candle = S.chart.addCandlestickSeries({
      upColor: "#10b981", downColor: "#ef4444", borderVisible: false, wickUpColor: "#10b981", wickDownColor: "#ef4444",
      priceLineColor: "#22c55e", priceLineStyle: 3,
      autoscaleInfoProvider: function () {          // المقياس يتبع الشموع الظاهرة + الخطوط القريبة فقط، فلا تنضغط الشموع بسبب هدف بعيد
        var vr = S.chart && S.chart.timeScale().getVisibleLogicalRange();
        if (!vr || !S.bars.length) return null;
        var a = Math.max(0, Math.floor(vr.from)), b = Math.min(S.bars.length - 1, Math.ceil(vr.to)), lo = Infinity, hi = -Infinity, i;
        for (i = a; i <= b; i++) { if (S.bars[i].low < lo) lo = S.bars[i].low; if (S.bars[i].high > hi) hi = S.bars[i].high; }
        if (!isFinite(lo)) return null;
        var last = S.bars[S.bars.length - 1].close, tol = last * 0.003;
        S.lines.forEach(function (l) {
          var pr = l && l.options ? l.options().price : null;
          if (pr != null && Math.abs(pr - last) <= tol) { if (pr < lo) lo = pr; if (pr > hi) hi = pr; }
        });
        var pad = Math.max((hi - lo) * 0.08, last * 0.0004);
        S.dbgAuto = [+(lo - pad).toFixed(2), +(hi + pad).toFixed(2), S.lines.length, a, b];
        return { priceRange: { minValue: lo - pad, maxValue: hi + pad } };
      }
    });
    S.vol = S.chart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "vol", lastValueVisible: false, priceLineVisible: false });
    S.chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } });
    S.proj = S.chart.addLineSeries({ color: "#22d3ee", lineWidth: 2, lineStyle: 2, lastValueVisible: false, priceLineVisible: false,
      crosshairMarkerVisible: false, pointMarkersVisible: true, autoscaleInfoProvider: function () { return null; } });
    var emaOpt = { lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: function () { return null; } };
    S.ema20 = S.chart.addLineSeries(Object.assign({ color: "#facc15" }, emaOpt));
    S.ema50 = S.chart.addLineSeries(Object.assign({ color: "#3b82f6" }, emaOpt));
    setInterval(function () { updEma(false); }, 4000);
    S.chart.subscribeCrosshairMove(function (p) {
      var d = p && p.seriesData && p.seriesData.get(S.candle);
      if (!d) { legend(S.bars[S.bars.length - 1]); return; }
      legend(d);
    });
    window.addEventListener("resize", function () { S.sig = ""; });
    zonesLoop();
  }
  function legend(b) {
    if (!b) { $("legend").textContent = ""; return; }
    $("legend").textContent = "O " + L.fmt(b.open) + "  H " + L.fmt(b.high) + "  L " + L.fmt(b.low) + "  C " + L.fmt(b.close);
  }

  /* ───────────── البيانات ───────────── */
  function toBars(rows) {
    var bars = new Array(rows.length), vols = new Array(rows.length);
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      bars[i] = { time: r[0], open: r[1], high: r[2], low: r[3], close: r[4], value: r[5] };
      vols[i] = { time: r[0], value: r[5], color: r[4] >= r[1] ? "#10b98133" : "#ef444433" };
    }
    return { bars: bars, vols: vols };
  }
  function hlPost(body) {
    return fetch(C.HL_REST, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) { if (!r.ok) throw new Error("HL " + r.status); return r.json(); });
  }
  function hlCandles(interval, startSec) {
    return hlPost({ type: "candleSnapshot", req: { coin: C.HL_COIN, interval: interval, startTime: Math.floor(startSec * 1000),
      endTime: Date.now() } }).then(function (a) {
      return a.map(function (x) {
        return { time: Math.floor(x.t / 1000), open: +x.o, high: +x.h, low: +x.l, close: +x.c, value: +x.v };
      });
    });
  }
  function shifted(b, off) {
    return { time: b.time, open: b.open + off, high: b.high + off, low: b.low + off, close: b.close + off, value: b.value };
  }
  /* فرق Hyperliquid عن معيار SPX: نقارن آخر شموع 5 دقائق مشتركة مع لقطة المصدّر (نفس طريقة البوت). */
  function computeOffset() {
    return (S.snap5 ? Promise.resolve() : loadSnap5()).then(function () {
      var snap = S.snap5;
      if (!snap || !snap.length) return null;
      return hlCandles("5m", snap[snap.length - 1].time - 4 * 3600).then(function (hl) {
        var off = L.offset(snap, hl);
        try { S.offDbg = L.offsetStats(snap, hl); } catch (e) { /* تجاهل */ }
        S.offset = off;
        return off;
      });
    }).catch(function () { S.offset = null; return null; });
  }
  function loadSnap5() {
    return getJSON(C.DATA_URL + "candles_5m.json").then(function (d) {
      S.snap5 = d.bars.map(function (r) { return { time: r[0], close: r[4] }; });
    });
  }

  function loadTF(tf, keepView) {
    S.tf = tf; localStorage.setItem("tf", tf);
    $("tfName").textContent = tf === "1h" ? "1H" : tf === "4h" ? "4H" : tf === "1d" ? "1D" : tf;
    [].forEach.call($("tfs").children, function (b) { b.classList.toggle("on", b.dataset.tf === tf); });
    var p;
    if (tf === "3m") {
      p = computeOffset().then(function (off) {
        if (off === null) throw new Error("no offset");
        return hlCandles("3m", Date.now() / 1000 - 9 * 86400).then(function (a) {
          return a.map(function (b) { var x = shifted(b, off); x.value = 0; return [x.time, x.open, x.high, x.low, x.close, 0]; });
        });
      }).catch(function () { note("إطار 3 دقائق يحتاج Hyperliquid وتعذر الوصول له الآن", 6000); return []; });
    } else {
      p = getJSON(C.DATA_URL + "candles_" + tf + ".json").then(function (d) { return d.bars; });
    }
    return p.then(function (rows) {
      var r = toBars(rows); S.bars = r.bars;
      var range = keepView ? S.chart.timeScale().getVisibleLogicalRange() : null;
      S.candle.setData(S.bars); S.vol.setData(r.vols);
      if (range) S.chart.timeScale().setVisibleLogicalRange(range); else initialView();
      legend(S.bars[S.bars.length - 1]);
      renderOverlays();
      if (S.bars.length && !S.price) setPrice(S.bars[S.bars.length - 1].close, S.bars[S.bars.length - 1].time);
      startFeed(true);
    }).catch(function (e) { note("تعذر تحميل بيانات " + tf + ": " + e.message, 8000); });
  }
  function initialView() {
    var n = S.bars.length, show = { "3m": 160, "5m": 160, "15m": 130, "1h": 110, "4h": 100, "1d": 120 }[S.tf] || 120;
    S.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - show), to: n + 14 });
  }

  /* ───────────── ما يضيفه المستخدم: مناطق دعم/مقاومة وسيولة (تُحفظ على الجهاز) ───────────── */
  function jget(k, d) { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } }
  function jset(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* تجاهل */ } }
  S.my = jget("myzones", []);
  S.liq = jget("liq", { call: [{}, {}, {}], put: [{}, {}, {}] });
  function parseAmt(t) {
    var m = /^\s*([\d.,]+)\s*([kmbKMB]?)/.exec(String(t || ""));
    if (!m) return 0;
    return parseFloat(m[1].replace(/,/g, "")) * ({ "": 1, K: 1e3, M: 1e6, B: 1e9 }[m[2].toUpperCase()]);
  }
  function addZone(kind) {
    var a = prompt((kind === "s" ? "منطقة دعم (أخضر)" : "منطقة مقاومة (أحمر)") + "\nاكتب السعرين، مثال: 7200-7230");
    if (!a) return;
    var n = a.replace(/,/g, "").match(/\d+(\.\d+)?/g);
    if (!n || n.length < 2) { note("اكتب سعرين مثل 7200-7230", 4000); return; }
    var x = parseFloat(n[0]), y = parseFloat(n[1]);
    S.my.push({ id: Date.now(), kind: kind, lo: Math.min(x, y), hi: Math.max(x, y) });
    jset("myzones", S.my); renderMy(); renderOverlays();
  }
  function renderMy() {
    $("myZones").innerHTML = S.my.length ? S.my.map(function (z) {
      return "<li class='" + z.kind + "'><span>" + (z.kind === "s" ? "دعم" : "مقاومة") + " <b>" + L.fmt(z.lo) + " – " + L.fmt(z.hi) +
        "</b></span><button data-id='" + z.id + "' aria-label='حذف'>×</button></li>";
    }).join("") : "<li><span class='st mute'>ما أضفت مناطق بعد</span></li>";
  }
  function liqBars() {                                       // نحدّث أطوال الأعمدة فقط بدون إعادة بناء الحقول (حتى لا يضيع المؤشر)
    var max = 0, bars = $("liq").querySelectorAll(".bar i"), k = 0;
    ["call", "put"].forEach(function (s) { S.liq[s].forEach(function (r) { max = Math.max(max, parseAmt(r.v)); }); });
    ["call", "put"].forEach(function (s) { S.liq[s].forEach(function (r) { bars[k++].style.width = (max ? Math.round(parseAmt(r.v) / max * 100) : 0) + "%"; }); });
  }
  function renderLiq() {
    var box = $("liq"), max = 0;
    ["call", "put"].forEach(function (s) { S.liq[s].forEach(function (r) { max = Math.max(max, parseAmt(r.v)); }); });
    box.innerHTML = ["call", "put"].map(function (s) {
      return "<div class='" + (s === "call" ? "c" : "p") + "'><h3>" + (s === "call" ? "أعلى 3 كول" : "أعلى 3 بوت") + "</h3>" +
        S.liq[s].map(function (r, i) {
          var w = max ? Math.round(parseAmt(r.v) / max * 100) : 0;
          return "<div class='row'><input inputmode='decimal' placeholder='السترايك' data-s='" + s + "' data-i='" + i + "' data-f='k' value='" + esc(r.k || "") +
            "'><input placeholder='230M' data-s='" + s + "' data-i='" + i + "' data-f='v' value='" + esc(r.v || "") + "'><div class='bar'><i style='width:" + w + "%'></i></div></div>";
        }).join("") + "</div>";
    }).join("");
  }


  /* ───────────── قائمة الخيارات: كول / بوت / تحليل / قناة / المحزم (نفس أوامر تلجرام، ترسم على الشارت وتُقفل) ───────────── */
  S.scenOn = jget("scenOn", {});
  S.chanSer = [];
  var SCEN_ITEMS = [
    { k: "call", t: "🟢 كول" }, { k: "put", t: "🔴 بوت" }, { k: "both", t: "🎯 تحليل (كول + بوت + قناة)" },
    { k: "channel", t: "〰️ قناة الموجة" }, { k: "brief", t: "🪖 المحزم (ملخص الأرقام)" }
  ];
  function scenIsOn(k) { return k === "both" ? !!(S.scenOn.call && S.scenOn.put && S.scenOn.channel) : !!S.scenOn[k]; }
  function scenToggle(k, on) {
    if (on === undefined) on = !scenIsOn(k);
    if (k === "both") { ["call", "put", "channel"].forEach(function (x) { S.scenOn[x] = on; }); } else { S.scenOn[k] = on; }
    jset("scenOn", S.scenOn); renderMenu(); renderOverlays();
  }
  function renderMenu() {
    var m = $("menu"); if (!m) return;
    m.innerHTML = "";
    SCEN_ITEMS.forEach(function (it) {
      var b = document.createElement("button"); b.dataset.k = it.k; b.className = scenIsOn(it.k) ? "on" : "";
      b.innerHTML = '<span class="chk">' + (scenIsOn(it.k) ? "✓" : "") + '</span><span class="mt"><span></span><small></small></span>';
      b.querySelector(".mt > span").textContent = it.t;
      var sc = S.levels && S.levels.scen;
      if (sc && S.scenOn[it.k] && it.k !== "both") { var d = scenText(it.k, sc); b.querySelector("small").textContent = d.head + (d.lines[0] ? " — " + d.lines[0] : ""); }
      m.appendChild(b);
    });
    var any = SCEN_ITEMS.some(function (it) { return scenIsOn(it.k); });
    var x = document.createElement("button"); x.dataset.k = "off"; x.className = "off"; x.textContent = "✕ إغلاق كل الخيارات";
    if (any) m.appendChild(x);
    $("menuBtn").classList.toggle("on", any);
  }
  function scenText(k, sc) {
    if (k === "call" || k === "put") { var p = sc.plans[k]; return { title: k === "call" ? "🟢 كول" : "🔴 بوت", lines: p.text.slice(1), head: p.text[0] }; }
    if (k === "channel") {
      var fr = sc.channel.frames.map(function (f) { return "قناة " + f.label + ": " + (f.dir > 0 ? "صاعدة 🟢" : "هابطة 🔴") + (f.broken ? " 💥 مكسورة" : ""); });
      return { title: "〰️ قناة الموجة", head: fr[0] || "القناة غير واضحة", lines: fr.slice(1).concat((sc.channel.text || "").split("\n")) };
    }
    var b = sc.brief, f = function (v) { return v == null ? "—" : Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
    return { title: "🪖 المحزم", head: "الاتجاه اللحظي: " + sc.trend + " | SPX " + f(sc.price),
      lines: ["VWAP " + f(b.vwap) + " | متوسط شمعة 5د " + f(b.atr5), "قمة/قاع الجلسة " + f(b.day_high) + " / " + f(b.day_low),
        "أمس: قمة " + f(b.prev_high) + " قاع " + f(b.prev_low) + " إغلاق " + f(b.prev_close)]
        .concat(sc.votes.map(function (v) { return (v.v > 0 ? "🟢 " : v.v < 0 ? "🔴 " : "⚪ ") + v.name; }))
        .concat(["للحوار مع المحزم نفسه استخدم تلجرام."]) };
  }
  function drawScen(lv) {
    var sc = lv && lv.scen; if (!sc) return;
    ["call", "put"].forEach(function (side) {
      if (!S.scenOn[side] || !sc.plans[side]) return;
      var p = sc.plans[side], g = side === "call", W = g ? "CALL " : "PUT ", col = g ? "#22c55e" : "#ef4444";
      [[p.level, W + "دخول " + (g ? "فوق " : "تحت ") + p.level, col, 0, 2], [p.t1, W + "هدف 1", col, 2, 1],
       [p.t2, W + "هدف 2", col, 2, 1], [p.stop, W + "وقف", "#f59e0b", 2, 1]].forEach(function (r) {
        S.lines.push(mkLine({ price: r[0], color: r[2], lineWidth: r[4], lineStyle: r[3], axisLabelVisible: true, title: r[1] }));
      });
    });
    if (S.scenOn.channel && sc.channel && S.bars.length > 2) {
      var times = S.bars.map(function (b) { return b.time; }), n = times.length, step = STEP[S.tf] || 300;
      sc.channel.frames.forEach(function (f) {
        var col = f.minutes >= 60 ? "#38bdf8" : "#a78bfa";
        f.lines.forEach(function (ln, idx) {
          var slope = (ln.p2 - ln.p1) / (ln.t2 - ln.t1), at = function (t) { return ln.p1 + slope * (t - ln.t1); };
          var from = Math.max(L.snap(times, ln.t1), times[0]), pts = [];
          times.forEach(function (t) { if (t >= from) pts.push({ time: t, value: +at(t).toFixed(2) }); });
          for (var i = 1; i <= 8; i++) { var tt = times[n - 1] + i * step; pts.push({ time: tt, value: +at(tt).toFixed(2) }); }
          if (pts.length < 2) return;
          var ser = S.chart.addLineSeries({ color: col, lineWidth: 2, lineStyle: idx ? 2 : 0, priceLineVisible: false, lastValueVisible: false,
            crosshairMarkerVisible: false, autoscaleInfoProvider: function () { return null; } });
          ser.setData(pts); S.chanSer.push(ser);
        });
      });
    }
  }

  /* ───────────── مستويات البوت ───────────── */
  var COLORS = { stop: "#ef4444", trail: "#f59e0b", trigger: "#22d3ee", tp: "#cbd5e1", gex: "#c084fc" };

  /* ───────────── المتوسطات المتحركة (أصفر 20 / أزرق 50) ───────────── */
  function emaArr(period) {
    var k = 2 / (period + 1), e = null, out = [];
    S.bars.forEach(function (b) { e = e === null ? b.close : b.close * k + e * (1 - k); out.push({ time: b.time, value: +e.toFixed(2) }); });
    return out;
  }
  function updEma(full) {
    if (!S.ema20) return;
    var on = !!S.show.ema && S.bars.length > 60;
    S.ema20.applyOptions({ visible: on }); S.ema50.applyOptions({ visible: on });
    if (!on) return;
    var a = emaArr(20), b = emaArr(50);
    if (full) { S.ema20.setData(a); S.ema50.setData(b); }
    else { a.slice(-1).forEach(function (p) { S.ema20.update(p); }); b.slice(-1).forEach(function (p) { S.ema50.update(p); }); }
  }
  S.tags = [];
  function mkLine(o) {                                  // العنوان يُرسم شفافاً فوق الشارت (لا يغطي الشموع)، والمحور يبقى برقم السعر فقط
    var t = o.title; o.title = "";
    var l = S.candle.createPriceLine(o);
    if (t) S.tags.push({ price: o.price, title: t, color: o.color });
    return l;
  }
  var STEP = { "3m": 180, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400 };
  function futureGrid(n) {                                       // أزمنة شموع مستقبلية بعد آخر شمعة
    var last = S.bars[S.bars.length - 1].time, st = STEP[S.tf] || 300, out = [], i;
    for (i = 1; i <= n; i++) out.push(last + i * st);
    return out;
  }
  function nearestIdx(grid, t) {
    var lo = 0, hi = grid.length - 1;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (grid[mid] < t) lo = mid + 1; else hi = mid; }
    return lo > 0 && Math.abs(grid[lo - 1] - t) <= Math.abs(grid[lo] - t) ? lo - 1 : lo;
  }
  function densify(pts, extra) {                                 // خط مستقيم على شبكة الشموع: بدون هذا تتكدس النقاط على شموع متجاورة ويصير الخط عمودياً
    var grid = S.bars.map(function (b) { return b.time; }).concat(futureGrid(extra)), sp = [];
    pts.forEach(function (p) { var i = nearestIdx(grid, p.time); if (!sp.length || i > sp[sp.length - 1].i) sp.push({ i: i, v: p.value }); });
    if (sp.length < 2) return [];
    var out = [], k = 0, i;
    for (i = sp[0].i; i <= sp[sp.length - 1].i; i++) {
      while (k < sp.length - 2 && i > sp[k + 1].i) k++;
      var a = sp[k], b = sp[k + 1], f = b.i === a.i ? 0 : (i - a.i) / (b.i - a.i);
      out.push({ time: grid[i], value: +(a.v + (b.v - a.v) * f).toFixed(2) });
    }
    return out;
  }
  function renderOverlays() {
    S.tags = []; updEma(true);
    S.lines.forEach(function (l) { S.candle.removePriceLine(l); }); S.lines = [];
    S.chanSer.forEach(function (x) { try { S.chart.removeSeries(x); } catch (e) { /* تجاهل */ } }); S.chanSer = [];
    var lv = S.levels;
    S.candle.setMarkers([]); S.proj.setData([]);
    S.sig = "";
    if (!lv) return;
    if (S.show.levels) {
      lv.levels.forEach(function (x) {
        var c = x.id === "TP1" || x.id === "TP2" ? "#60a5fa" : COLORS[x.role] || "#94a3b8";
        S.lines.push(mkLine({ price: x.price, color: c, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: x.label }));
      });
    }
    if (S.show.liq) {
      ["call", "put"].forEach(function (side) {
        S.liq[side].forEach(function (r) {
          var k = parseFloat(String(r.k || "").replace(/,/g, ""));
          if (!k) return;
          S.lines.push(mkLine({ price: k, color: side === "call" ? "#22c55e" : "#ef4444", lineWidth: 2, lineStyle: 3,
            axisLabelVisible: true, title: (side === "call" ? "CALL " : "PUT ") + k + (r.v ? " · " + String(r.v).toUpperCase() : "") }));
        });
      });
    }
    if (S.show.keys) {
      var ref = S.price || lv.price, src = lv.sr && lv.sr.length ? lv.sr : (lv.keys || []);
      var near = src.filter(function (k) { return Math.abs(k.price - ref) / ref < 0.025; });
      var up = near.filter(function (k) { return k.price >= ref; }).sort(function (a, b) { return a.price - b.price; }).slice(0, 5);
      var dn = near.filter(function (k) { return k.price < ref; }).sort(function (a, b) { return b.price - a.price; }).slice(0, 5);
      var seen = {};
      up.concat(dn).filter(function (k) {
        var key = k.price.toFixed(2);
        if (seen[key]) { seen[key].label = (seen[key].label || seen[key].id) + " + " + (k.label || k.id); return false; }
        seen[key] = { id: k.id, price: k.price, label: k.label }; k = seen[key]; return true;
      }).map(function (k) { return seen[k.price.toFixed(2)]; }).forEach(function (k) {
        var special = k.id === "CISD" || k.id === "TL", col = special ? "#60a5fa" : k.price >= ref ? "#f87171" : "#4ade80";
        S.lines.push(mkLine({ price: k.price, color: col, lineWidth: 1, lineStyle: 1, axisLabelVisible: true,
          title: (k.label || k.id) + (k.price >= ref && !special ? " (مقاومة)" : !special ? " (دعم)" : "") }));
      });
    }
    S.my.forEach(function (z) {
      [z.lo, z.hi].forEach(function (pr) {
        S.lines.push(mkLine({ price: pr, color: z.kind === "s" ? "#22c55e" : "#ef4444", lineWidth: 2, lineStyle: 0, axisLabelVisible: true,
          title: z.kind === "s" ? "دعم (مضاف)" : "مقاومة (مضافة)" }));
      });
    });
    drawScen(lv);
    if (S.show.waves && S.bars.length) {
      var times = S.bars.map(function (b) { return b.time; }), mk = [];
      lv.waves.forEach(function (w) {
        var col = COL[w.frame] || "#e2e8f0";
        w.pts.forEach(function (p) {
          mk.push({ time: L.snap(times, p.t), position: p.hi ? "aboveBar" : "belowBar", color: col, shape: "circle", text: p.n, size: 1 });
        });
      });
      var top = lv.waves[0];
      if (top) {
        mk.push({ time: times[times.length - 1], position: top.side > 0 ? "belowBar" : "aboveBar", color: top.side > 0 ? "#22c55e" : "#ef4444",
          shape: top.side > 0 ? "arrowUp" : "arrowDown", text: "✈ " + ({ W3: "موجة 3", W5: "موجة 5", C: "موجة C" }[top.kind]) });
      }
      mk.sort(function (a, b) { return a.time - b.time; });
      S.candle.setMarkers(mk);
    }
    if (S.show.proj && lv.waves[0]) {
      var w = lv.waves[0], pts = [], last = w.pts[w.pts.length - 1];
      pts.push({ time: last.t, value: last.p });
      w.proj.forEach(function (p) { pts.push({ time: p.t, value: p.p }); });
      pts = pts.filter(function (p, i) { return i === 0 || p.time > pts[i - 1].time; });
      S.proj.applyOptions({ color: COL[w.frame] || "#22d3ee" });
      S.proj.setData(densify(pts, 60));
    }
    renderPanel();
  }

  /* مناطق العرض والطلب: مستطيلات على كانفس فوق الشارت */
  function zonesLoop() {
    var cv = $("zones"), ctx = cv.getContext("2d");
    var DEBUG = /[?&]debug/.test(location.search);
    function frame() {
      try { draw(); } catch (e) {
        S.zerr = String(e && e.message || e);                       // أي خطأ في الرسم ما يوقف الحلقة
        if (!S.zshown) { S.zshown = true; note("خطأ برسم المناطق: " + S.zerr, 9000); }
      }
      if (DEBUG) try {
        var px = 0, d = ctx.getImageData(0, 0, cv.width, cv.height).data;
        for (var i = 3; i < d.length; i += 4 * 37) if (d[i] > 0) px++;
        cv.style.pointerEvents = "auto"; var rc = cv.getBoundingClientRect(), topEl = document.elementFromPoint(rc.left + rc.width / 2, rc.top + rc.height / 2); cv.style.pointerEvents = "";
        $("basis").textContent = "ZDBG top=" + (topEl ? (topEl.id || topEl.tagName) : "-") + " drawn=" + (S.zdrawn || 0) + " pixels=" + px + " canvas=" + cv.width + "x" + cv.height + " css=" + cv.clientWidth + "x" + cv.clientHeight +
          " zones=" + (S.levels ? S.levels.zones.length : -1) + " bars=" + S.bars.length + " vr=" + JSON.stringify(S.chart.timeScale().getVisibleLogicalRange()) +
          " y7000=" + S.candle.priceToCoordinate(7000) + " yZone=" + (S.levels && S.levels.zones[0] ? S.candle.priceToCoordinate(S.levels.zones[0].hi) : "-") + " pw=" + S.chart.priceScale("right").width() + " lastT=" + (S.bars.length ? new Date(S.bars[S.bars.length - 1].time * 1000).toISOString() : "-") + " xLast=" + (S.bars.length ? S.chart.timeScale().timeToCoordinate(S.bars[S.bars.length - 1].time) : "-") + " xFirstVis=" + (S.bars.length ? S.chart.timeScale().timeToCoordinate(S.bars[Math.max(0, Math.round((S.chart.timeScale().getVisibleLogicalRange() || {from: 0}).from))].time) : "-") + " yLast=" + (S.bars.length ? S.candle.priceToCoordinate(S.bars[S.bars.length - 1].close) : "-") + " yHi=" + (S.bars.length ? S.candle.priceToCoordinate(Math.max.apply(null, S.bars.slice(-160).map(function (b) { return b.high; }))) : "-") + " yLo=" + (S.bars.length ? S.candle.priceToCoordinate(Math.min.apply(null, S.bars.slice(-160).map(function (b) { return b.low; }))) : "-") + " tags=" + S.tags.length + "/" + (S.tdrawn || 0) + " auto=" + JSON.stringify(S.dbgAuto || null) + " pr=" + JSON.stringify([S.candle.coordinateToPrice(0), S.candle.coordinateToPrice(cv.clientHeight)]) + " tw=" + S.chart.timeScale().width() + " src=" + (S.yahoo ? "yahoo" : "hl") + " off=" + JSON.stringify(S.offDbg || null) + " err=" + (S.zerr || "-") + " Z=" + (S.zlog || []).join(";");
      } catch (e) { $("basis").textContent = "ZDBG error " + e.message; }
      requestAnimationFrame(frame);
    }
    function draw() {
      var w = cv.clientWidth, h = cv.clientHeight, dpr = window.devicePixelRatio || 1;
      if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); S.sig = ""; }
      var vr = S.chart.timeScale().getVisibleLogicalRange();
      var y0 = S.candle.priceToCoordinate(7000);
      var sig = [vr && vr.from, vr && vr.to, y0, S.tf, S.bars.length, S.show.zones, S.my.length, S.levels && S.levels.zones.length, S.tags.length, S.tags.map(function (t) { return t.price; }).join(",")].join("|");
      if (sig !== S.sig) {
        S.sig = sig;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h); S.zdrawn = 0; S.zlog = [];
        if (S.show.zones && (S.levels || S.my.length)) {
          var pa = S.chart.priceScale("right").width(), rightFull = w - (pa || 56);
          var allz = (S.levels ? S.levels.zones : []).concat(S.my.map(function (m) {
            return { kind: m.kind === "s" ? "demand" : "supply", lo: m.lo, hi: m.hi, t0: 0, mine: true, label: m.kind === "s" ? "دعم (مضاف)" : "مقاومة (مضافة)" };
          }));
          allz.forEach(function (z) {
            var ya = S.candle.priceToCoordinate(z.hi), yb = S.candle.priceToCoordinate(z.lo);
            if (ya === null || yb === null) return;
            if (Math.abs(yb - ya) < 20) { var mid = (ya + yb) / 2; ya = mid - 10; yb = mid + 10; }       // لا تصير المنطقة شريطاً رفيعاً ما ينشاف
            var xs = z.mine || !S.bars.length ? null : S.chart.timeScale().timeToCoordinate(L.snap(S.bars.map(function (b) { return b.time; }), z.t0));
            var x0 = xs === null ? 0 : Math.max(0, xs), supply = z.kind === "supply", right = rightFull;
            if (!z.mine && S.bars.length > 2) {                          // تنتهي بعد آخر شمعة بنحو 16 شمعة بدل أن تمتد لآخر الشارت
              var tsc = S.chart.timeScale(), xl = tsc.timeToCoordinate(S.bars[S.bars.length - 1].time), xp = tsc.timeToCoordinate(S.bars[S.bars.length - 2].time);
              if (xl !== null && xp !== null && xl - xp > 0) right = Math.min(rightFull, Math.max(x0 + 30, xl + 16 * (xl - xp)));
            }
            ctx.fillStyle = supply ? "rgba(239,68,68," + (z.mine || z.bot ? ".34" : ".22") + ")" : "rgba(34,197,94," + (z.mine || z.bot ? ".32" : ".2") + ")";
            ctx.strokeStyle = supply ? "rgba(239,68,68,.75)" : "rgba(34,197,94,.7)";
            S.zdrawn++; S.zlog.push([z.kind, Math.round(x0), Math.round(ya), Math.round(yb), Math.round(right)].join(","));
            ctx.lineWidth = z.mine || z.bot ? 2 : 1; ctx.fillRect(x0, ya, right - x0, yb - ya); ctx.strokeRect(x0 + .5, ya + .5, right - x0 - 1, yb - ya - 1);
            ctx.fillStyle = supply ? "#fca5a5" : "#86efac"; ctx.font = "bold 12px system-ui,Tahoma,sans-serif";
            ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.direction = "rtl";
            ctx.fillText(z.label, x0 + (right - x0) / 2, ya + (yb - ya) / 2);
          });
        }
        var rx = w - (S.chart.priceScale("right").width() || 56) - 6, items = [];
        S.tags.forEach(function (t) {
          var y = S.candle.priceToCoordinate(t.price);
          if (y !== null && y > 8 && y < h - 28) items.push({ y: y, t: t });
        });
        items.sort(function (a, b) { return a.y - b.y; }); S.tdrawn = items.length;
        var prev = -99; items.forEach(function (it) { it.ly = Math.max(it.y, prev + 22); prev = it.ly; });
        ctx.font = "bold 11px system-ui,Tahoma,sans-serif"; ctx.textAlign = "right"; ctx.textBaseline = "middle"; ctx.direction = "rtl";
        items.forEach(function (it) {
          var txt = it.t.title + " — " + L.fmt(it.t.price, 1), wd = ctx.measureText(txt).width + 18, x1 = 8 + wd, y0 = it.ly - 9;
          ctx.fillStyle = "rgba(11,18,32,.82)"; ctx.strokeStyle = it.t.color; ctx.lineWidth = 1.5;
          ctx.beginPath(); if (ctx.roundRect) ctx.roundRect(8, y0, wd, 18, 6); else ctx.rect(8, y0, wd, 18); ctx.fill(); ctx.stroke();
          ctx.fillStyle = it.t.color; ctx.fillText(txt, x1 - 9, it.ly + 1);
        });
      }
    }
    requestAnimationFrame(frame);
  }

  var chipSig = "";
  function chipsLoop() {
    var el = $("lgChips"); if (!el) return;
    var seen = {}, arr = S.tags.filter(function (t) { var k = t.title + t.price; if (seen[k]) return false; seen[k] = 1; return true; }).sort(function (a, b) { return b.price - a.price; });
    var sg = arr.map(function (t) { return t.title + t.price; }).join("|"); if (sg === chipSig) return; chipSig = sg;
    el.innerHTML = arr.map(function (t) { return "<span class='lc'>" + esc(t.title) + " " + L.fmt(t.price, 1) + "<i style='background:" + t.color + "'></i></span>"; }).join("");
  }
  setInterval(chipsLoop, 1500);

  /* مؤقت إغلاق الشمعة تحت آخر سعر مثل TradingView */
  function timerTick() {
    var el = $("timer"), now = Date.now() / 1000, end = L.nextClose(S.tf, now), last = S.bars[S.bars.length - 1];
    var y = last ? S.candle.priceToCoordinate(S.price !== null ? S.price : last.close) : null, h = $("chart").clientHeight;
    if (end === null || y === null || y < 14 || y > h - 40) { el.style.display = "none"; return; }
    el.style.display = "block"; el.textContent = L.clockText(end - now);
    el.style.top = Math.round(y + 11) + "px"; el.style.width = (S.chart.priceScale("right").width() || 56) + "px";
    el.style.background = last && last.close >= last.open ? "#10b981" : "#ef4444";
  }

  /* ───────────── اللوحة الجانبية ───────────── */
  var ICON = { armed: "✈️", cancel: "🚫", entry: "🎯", exit: "🏁", cross: "✓", info: "ⓘ" };
  function renderPanel() {
    var lv = S.levels, px = S.price;
    if (!lv) return;
    var tr = $("trend"); tr.className = "pill" + (lv.trend.dir < 0 ? " down" : lv.trend.dir === 0 ? " flat" : "");
    tr.textContent = (lv.trend.dir > 0 ? "↗ " : lv.trend.dir < 0 ? "↘ " : "↔ ") + "الاتجاه العام: " + lv.trend.label;
    tr.title = lv.trend.detail || "";
    $("signal").textContent = lv.signal.text;
    var w = lv.waves[0], more = [];
    if (w) {
      more.push("الفريم: " + w.frame + " | العائد/المخاطرة (هدف الوسيط): " +
        (w.median ? L.fmt(Math.abs(w.median - w.level) / Math.max(Math.abs(w.level - w.stop), 1e-9), 1) : "—") +
        " | (الهدف الممتد): " + L.fmt(w.rr, 1));
      if (w.htf) more.push(w.htf);
      if (w.internal === "fail") more.push("⚠️ التركيب الداخلي يخالف القواعد (علامة فقط)");
    }
    $("signalMore").innerHTML = more.map(function (m) { return "<div>" + esc(m) + "</div>"; }).join("");

    var rows = [], side = w ? w.side : 1, get = function (id) { return lv.levels.filter(function (x) { return x.id === id; })[0]; };
    var tps = lv.levels.filter(function (x) { return x.role === "tp"; });
    var tp2 = get("TP2") || tps[0], tpm = tps[tps.length - 1];
    if (tp2) rows.push(["الهدف المتوقع (" + tp2.id + ")", tp2.price, L.levelState("tp", tp2.price, px, side), tp2.label.split(" : ")[1]]);
    if (tpm && tpm !== tp2) rows.push(["الهدف الأقصى (" + tpm.id + ")", tpm.price, px !== null && (side > 0 ? px >= tpm.price : px <= tpm.price) ? { t: "تحقق", c: "ok" } : { t: "مراقب", c: "warn" }, tpm.label.split(" : ")[1]]);
    var tl = get("TRAIL"), st = get("STOP"), tg = get("TRIGGER");
    if (tg) rows.push(["نقطة الدخول (TRIGGER)", tg.price, L.levelState("trigger", tg.price, px, side), "إغلاق " + (side > 0 ? "فوق" : "تحت")]);
    if (tl) rows.push(["مستوى " + (side > 0 ? "الدعم" : "المقاومة") + " الحرج (TRAIL)", tl.price, L.levelState("trail", tl.price, px, side), ""]);
    if (st) rows.push(["وقف الخسارة (STOP)", st.price, L.levelState("stop", st.price, px, side), ""]);
    var m = L.market(Date.now() / 1000);
    var ms = { rth: ["مفتوح", "ok", "الجلسة الرسمية"], eth: ["ليلي", "warn", "عقود ES"], closed: ["مغلق", "mute", "السوق مغلق"], "break": ["استراحة", "mute", ""] }[m.state];
    var html = rows.map(function (r) {
      return "<tr><td>" + esc(r[0]) + (r[3] ? "<small>" + esc(r[3]) + "</small>" : "") + "</td><td>" + L.fmt(r[1]) +
        "</td><td class='st " + r[2].c + "'>" + (r[2].c === "ok" ? "● " : "") + r[2].t + "</td></tr>";
    }).join("");
    html += "<tr><td>حالة الجلسة</td><td>—</td><td class='st " + ms[1] + "'>" + ms[0] + "<small>" + ms[2] + "</small></td></tr>";
    if (!rows.length) html = "<tr><td colspan=3 class='st mute'>لا يوجد نموذج جاهز حالياً؛ المستويات الرئيسية متاحة بزر «أعلى/أدنى».</td></tr>" + html;
    $("rows").innerHTML = html;

    var items = S.local.concat((lv.alerts || []).map(function (a) { return { t: Date.parse(a.t) / 1000, kind: a.kind, text: a.text }; }))
      .sort(function (a, b) { return b.t - a.t; }).slice(0, 8);
    $("alerts").innerHTML = items.length ? items.map(function (a) {
      return "<li><span>" + (ICON[a.kind] || ICON.info) + "</span><div>" + esc(a.text) + "<span class='t'>" + L.hm(a.t, true) + " NY</span></div></li>";
    }).join("") : "<li class='empty'>لا توجد تنبيهات حديثة</li>";
  }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }

  function setPrice(p, t) {
    if (S.paused) return;
    var prev = S.lastPx;
    S.price = p; S.lastPx = p;
    $("px").textContent = L.fmt(p);
    try { $("hPx").textContent = L.fmt(p); } catch (e) { }
    if (S.prevClose) {
      var ch = (p / S.prevClose - 1) * 100, e = $("chg");
      e.textContent = (ch >= 0 ? "+" : "") + ch.toFixed(2) + "%"; e.className = "chg " + (ch >= 0 ? "up" : "down");
      try { $("hChg").textContent = e.textContent; $("hChg").className = e.className; } catch (e2) { }
    }
    if (prev !== null && S.levels && !S.backfill) {                                   // اختراق مستوى بين تحديثين
      S.levels.levels.forEach(function (x) {
        if ((prev < x.price && p >= x.price) || (prev > x.price && p <= x.price)) {
          S.local.unshift({ t: t || Date.now() / 1000, kind: "cross", text: "تم " + (p >= x.price ? "اختراق مستوى " : "كسر مستوى ") + x.id + " " + L.fmt(x.price) + (p >= x.price ? " صعوداً" : " هبوطاً") });
          S.local = S.local.slice(0, 6);
        }
      });
    }
    clearTimeout(setPrice.t); setPrice.t = setTimeout(renderPanel, 250);
  }

  /* ───────────── المصادر اللحظية ───────────── */
  function setSrc(kind, name, cls) {
    S.src.kind = kind; S.src.name = name;
    var e = $("src"); e.className = "badge " + (cls || ""); e.lastChild.textContent = name;
  }
  function onBar5(b) {
    if (S.paused) return;                                             // شمعة 5 دقائق بمعيار SPX
    S.src.last = Date.now();
    setPrice(b.close, b.time);
    if (S.tf === "3m") return;
    var bar = L.merge(S.bars, S.tf, b);
    if (bar) S.candle.update({ time: bar.time, open: bar.open, high: bar.high, low: bar.low, close: bar.close });
  }
  function onBar3(b) {
    S.src.last = Date.now(); setPrice(b.close, b.time);
    var x = shifted(b, S.offset || 0), last = S.bars[S.bars.length - 1];
    if (last && last.time === x.time) { last.high = Math.max(last.high, x.high); last.low = Math.min(last.low, x.low); last.close = x.close; S.candle.update(last); }
    else if (!last || x.time > last.time) { x.value = 0; S.bars.push(x); S.candle.update(x); }
  }
  function stopFeed() {
    if (S.ws) { try { S.ws.onclose = null; S.ws.close(); } catch (e) { /* تجاهل */ } S.ws = null; }
    clearInterval(S.poll); S.poll = null;
  }
  function wantSource() {
    var m = L.market(Date.now() / 1000);
    if (m.state === "rth" && S.yahoo !== false && (C.PROXY_URL || S.yahoo === true)) return "yahoo";
    return "hl";
  }
  function startFeed(force) {
    var want = wantSource();
    if (!force && want === S.want && (S.ws || S.poll)) return;
    stopFeed(); S.want = want;
    var m = L.market(Date.now() / 1000);
    if (want === "yahoo") return startYahoo();
    computeOffset().then(function (off) {
      if (off === null && S.tf !== "3m") {
        // بدون فرق ثابت ما نخلط أسعار Hyperliquid مع شموع SPX
        setSrc("none", "التحديث اللحظي متوقف (لا توجد شموع مشتركة)", "bad");
        if (S.offsetWarned !== true) { note("تعذر ضبط فرق السعر مع Hyperliquid؛ يبقى الشارت على آخر لقطة", 8000); S.offsetWarned = true; }
        return;
      }
      S.offsetWarned = false;
      $("basis").textContent = "فرق Hyperliquid عن SPX: " + L.fmt(off, 1);
      startHL(off || 0, m);
    });
  }
  function startHL(off, m) {
    var name = "Hyperliquid 24/7" + (m.state === "rth" && !C.PROXY_URL ? " (بدل Yahoo: بدون وسيط)" : "");
    setSrc("hl", name + " — يتصل…", "warn");
    var from = (S.bars.length ? S.bars[S.bars.length - 1].time : Date.now() / 1000 - 3600) - 3600;
    var iv = S.tf === "3m" ? "3m" : "5m";
    var apply = function (b) { var x = shifted(b, off); if (S.tf === "3m") onBar3(b); else onBar5(x); };
    S.backfill = true;
    hlCandles(iv, Math.max(from, Date.now() / 1000 - 86400)).then(function (a) { a.forEach(apply); S.backfill = false; S.lastPx = S.price; })
      .catch(function () { S.backfill = false; });
    var ws;
    try { ws = new WebSocket(C.HL_WS); } catch (e) { return pollHL(apply, iv, name); }
    S.ws = ws;
    ws.onopen = function () {
      S.wsTries = 0; setSrc("hl", name + " — لحظي", "ok");
      ws.send(JSON.stringify({ method: "subscribe", subscription: { type: "candle", coin: C.HL_COIN, interval: iv } }));
    };
    ws.onmessage = function (ev) {
      try {
        var d = JSON.parse(ev.data);
        if (d.channel === "candle" && d.data) {
          var x = d.data; apply({ time: Math.floor(x.t / 1000), open: +x.o, high: +x.h, low: +x.l, close: +x.c, value: +x.v });
          setSrc("hl", name + " — لحظي", "ok");
        }
      } catch (e) { /* رسالة غير مفهومة */ }
    };
    ws.onclose = function () {
      S.ws = null;
      if (++S.wsTries > 3) return pollHL(apply, iv, name);
      setSrc("hl", name + " — إعادة اتصال…", "warn");
      setTimeout(function () { startFeed(true); }, Math.min(2000 * S.wsTries, 8000));
    };
    ws.onerror = function () { try { ws.close(); } catch (e) { /* تجاهل */ } };
  }
  function pollHL(apply, iv, name) {
    setSrc("hl", name + " — تحديث كل 5 ث", "warn");
    clearInterval(S.poll);
    S.poll = setInterval(function () {
      hlCandles(iv, Date.now() / 1000 - 900).then(function (a) { a.forEach(apply); setSrc("hl", name + " — تحديث كل 5 ث", "ok"); })
        .catch(function () { setSrc("hl", name + " — انقطع", "bad"); });
    }, 5000);
  }
  (function () {                       // رابط الوسيط من العنوان ?proxy=… ويُحفظ على الجهاز
    try {
      var q = new URLSearchParams(location.search).get("proxy");
      if (q === "off") localStorage.removeItem("proxy");
      else if (q && /^https:\/\/[\w.-]+\.workers\.dev/.test(q)) localStorage.setItem("proxy", q);
      if (!C.PROXY_URL) C.PROXY_URL = localStorage.getItem("proxy") || "";
    } catch (e) {}
  })();
  function startYahoo() {
    var base = (C.PROXY_URL || "").replace(/\/$/, "");
    var url = (base || "https://query1.finance.yahoo.com") + (base ? "/chart" : "/v8/finance/chart/%5EGSPC") +
      (base ? "?symbol=%5EGSPC&interval=1m&range=1d" : "?interval=1m&range=1d");
    var tick = function () {
      fetch(url).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (j) {
        var r0 = j.chart.result[0], ts = r0.timestamp || [], q = r0.indicators.quote[0], buckets = {};
        for (var i = Math.max(0, ts.length - 12); i < ts.length; i++) {
          if (q.close[i] === null) continue;
          var t5 = L.bucket("5m", ts[i]), b = buckets[t5];
          if (!b) buckets[t5] = { time: t5, open: q.open[i], high: q.high[i], low: q.low[i], close: q.close[i], value: q.volume[i] || 0 };
          else { b.high = Math.max(b.high, q.high[i]); b.low = Math.min(b.low, q.low[i]); b.close = q.close[i]; }
        }
        Object.keys(buckets).sort().forEach(function (k) { onBar5(buckets[k]); });
        S.yahoo = true; setSrc("yahoo", "Yahoo Finance — لحظي", "ok");
      }).catch(function () {
        S.yahoo = false; stopFeed(); S.want = null;
        note("Yahoo غير متاح من المتصفح (CORS)، تم التحويل إلى Hyperliquid. اضبط PROXY_URL في config.js لتفعيل Yahoo.", 9000);
        startFeed(true);
      });
    };
    setSrc("yahoo", "Yahoo Finance — يتصل…", "warn");
    tick(); S.poll = setInterval(tick, 5000);
  }

  /* ───────────── التحديث الدوري ───────────── */
  function refreshStatic(first) {
    return Promise.all([getJSON(C.DATA_URL + "levels.json"), getJSON(C.DATA_URL + "meta.json"), getJSON(C.DATA_URL + "candles_1d.json")])
      .then(function (r) {
        S.levels = r[0]; S.meta = r[1];
        var d = r[2].bars; if (d.length >= 2) { var l = d[d.length - 1], today = L.ny(Date.now() / 1000).date; S.prevClose = L.ny(l[0]).date === today && L.market(Date.now() / 1000).open ? d[d.length - 2][4] : d[d.length - 1][4]; }
        $("gen").textContent = "آخر تصدير للبوت: " + L.hm(S.meta.generated, true) + " NY" + (S.meta.basis ? " | أساس ES−SPX: " + L.fmt(S.meta.basis, 1) : "");
        var changed = S.generated !== S.meta.generated; S.generated = S.meta.generated;
        if (changed) S.snap5 = null;                                   // لقطة جديدة: نعيد حساب الفرق
        if (!first && changed) return loadTF(S.tf, true);
        renderOverlays();
      }).catch(function (e) { note("تعذر تحميل مخرجات البوت: " + e.message, 8000); });
  }
  function clock() {
    var m = L.market(Date.now() / 1000), e = $("mkt");
    var t = { rth: ["السوق مفتوح (الجلسة الرسمية)", "ok"], eth: ["السوق مغلق (جلسة ليلية: عقود ES)", "warn"], closed: ["السوق مغلق (عطلة)", ""], "break": ["استراحة العقود", ""] }[m.state];
    e.className = "badge " + t[1]; e.lastChild.textContent = t[0];
    if (S.src.last && Date.now() - S.src.last > 90000 && S.src.kind === "hl" && S.want === "hl" && L.market(Date.now() / 1000).state !== "closed") setSrc("hl", S.src.name.split(" — ")[0] + " — بدون تحديث", "warn");
    var w = wantSource(); if (w !== S.want) startFeed(true);
  }

  /* ───────────── التشغيل ───────────── */
  function zoom(f) {
    var ts = S.chart.timeScale(), r = ts.getVisibleLogicalRange(); if (!r) return;
    var span = (r.to - r.from) * f;
    ts.setVisibleLogicalRange({ from: r.to - span, to: r.to });
  }
  function bind() {
    $("zin").onclick = function () { zoom(0.7); };
    $("zout").onclick = function () { zoom(1.45); };
    $("zfit").onclick = function () { S.chart.priceScale("right").applyOptions({ autoScale: true }); initialView(); };
    $("zfull").onclick = function () {
      var c = document.querySelector(".chartcard"), on = c.classList.toggle("full");
      document.body.style.overflow = on ? "hidden" : ""; $("zfull").textContent = on ? "✕" : "⤢";
      setTimeout(function () { S.sig = ""; }, 60);
    };
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && document.querySelector(".chartcard.full")) $("zfull").onclick(); });
    $("addSup").onclick = function () { addZone("s"); };
    $("addRes").onclick = function () { addZone("r"); };
    $("myZones").addEventListener("click", function (e) {
      var id = e.target.dataset && e.target.dataset.id; if (!id) return;
      S.my = S.my.filter(function (z) { return String(z.id) !== id; }); jset("myzones", S.my); renderMy(); renderOverlays();
    });
    $("liq").addEventListener("change", function (e) {
      var d = e.target.dataset; if (!d || !d.s) return;
      S.liq[d.s][+d.i][d.f] = e.target.value.trim(); jset("liq", S.liq); liqBars(); renderOverlays();
    });
    renderMy(); renderLiq();
    $("tfs").addEventListener("click", function (e) { var t = e.target.dataset && e.target.dataset.tf; if (t && t !== S.tf) { stopFeed(); S.want = null; loadTF(t, false); } });
    $("tog").addEventListener("click", function (e) {
      var k = e.target.dataset && e.target.dataset.k; if (!k) return;
      S.show[k] = !S.show[k]; e.target.classList.toggle("on", S.show[k]);
      localStorage.setItem("show2", JSON.stringify(S.show)); renderOverlays();
    });
    [].forEach.call($("tog").children, function (b) { b.classList.toggle("on", !!S.show[b.dataset.k]); });
    $("hideLv").onclick = function () {
      var hide = !S.hidAll; S.hidAll = hide;
      ["levels", "zones", "waves", "proj", "keys", "liq"].forEach(function (k) { S.show[k] = !hide; });
      [].forEach.call($("tog").children, function (b) { b.classList.toggle("on", !!S.show[b.dataset.k]); });
      $("hideLv").textContent = hide ? "إظهار المستويات" : "إخفاء المستويات"; $("hideLv").classList.toggle("on", hide); renderOverlays();
    };
    $("pauseBtn").onclick = function () {
      S.paused = !S.paused; $("pauseBtn").textContent = S.paused ? "▶ استئناف" : "⏸ إيقاف مؤقت"; $("pauseBtn").classList.toggle("on", S.paused);
    };
    $("popBtn").onclick = function () { location.href = location.pathname + "?chart=1&tf=" + S.tf; };
    $("backBtn").onclick = function () { location.href = location.pathname; };
    if (/[?&]chart=1/.test(location.search)) { document.body.classList.add("chartonly"); document.querySelector(".chartcard").classList.add("full"); $("zfull").style.display = "none"; $("backBtn").style.display = "block"; setTimeout(function () { S.sig = ""; }, 100); }
    renderMenu();
    $("menuBtn").addEventListener("click", function (e) { e.stopPropagation(); $("menu").classList.toggle("open"); });
    $("menu").addEventListener("click", function (e) {
      var b = e.target.closest("button"), k = b && b.dataset.k; if (!k) return;
      if (k === "off") { ["call", "put", "channel", "brief"].forEach(function (x) { S.scenOn[x] = false; }); jset("scenOn", S.scenOn); renderMenu(); renderOverlays(); return; }
      scenToggle(k);
      if (scenIsOn(k) && !(S.levels && S.levels.scen)) note("بيانات الخيارات غير متوفرة بعد، تتحدث مع التصدير القادم", 5000);
    });
    document.addEventListener("click", function (e) { if (!e.target.closest(".menuwrap")) $("menu").classList.remove("open"); });
  }
  function boot() {
    ensureLib().then(function () {
      build(); bind();
      return refreshStatic(true);
    }).then(function () { return loadTF(S.tf, false); }).then(function () {
      clock(); setInterval(clock, 15000); setInterval(timerTick, 1000); timerTick();
      setInterval(function () { refreshStatic(false); }, (C.REFRESH_SECONDS || 120) * 1000);
    }).catch(function (e) { note(String(e.message || e), 10000); });
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(function () { /* اختياري */ });
  }
  window.__dash = S;
  boot();
})();
