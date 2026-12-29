/* الصفحة الرئيسية: تقرأ data/home.json و data/gamma.json اللي يصدّرها البوت كل 10 دقائق. */
(function () {
  "use strict";
  var tg = window.Telegram && window.Telegram.WebApp;
  if (tg) { tg.ready(); tg.expand(); }

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function num(x) { return x === null || x === undefined || x === "" ? "—" : Number(x).toLocaleString("en-US", { maximumFractionDigits: 1 }); }
  function cls(d) { return d > 0 ? "up" : d < 0 ? "dn" : "flat"; }
  function when(t) {
    return new Date(t * 1000).toLocaleString("ar", { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
  }
  function row(parent, a, b, c) {
    var r = el("div", "row");
    r.appendChild(el("span", "mute", a));
    r.appendChild(el("span", c, b));
    parent.appendChild(r);
  }
  function empty(parent, text) { parent.replaceChildren(el("div", "box mute", text)); }

  function market() {
    var p = {};
    new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(new Date()).forEach(function (x) { p[x.type] = x.value; });
    var m = Number(p.hour) * 60 + Number(p.minute), week = p.weekday !== "Sat" && p.weekday !== "Sun";
    var text = week && m >= 570 && m < 960 ? "🟢 السوق مفتوح" : week && m >= 240 && m < 570 ? "🌙 قبل الافتتاح" : "🔴 السوق مقفل";
    $("mkt").textContent = text;
  }

  var SIDE = { CALL: "🟩 كول", PUT: "🟥 بوت" };
  function result(r) {
    if (r.result === "target") return ["✅ وصل المتوقع", "up"];
    if (r.quick_hit === "1") return ["✅ وصل السريع", "up"];
    if (r.result === "stop") return ["🛑 ضرب الوقف", "dn"];
    return ["⌛ انتهى الوقت", "flat"];
  }
  function signal(r) {
    var b = el("div", "box"), res = result(r);
    row(b, r.date + " · " + r.time_ny + " نيويورك", res[0], res[1]);
    row(b, "الاتجاه", SIDE[r.side] + " (" + r.strength + ")");
    row(b, "وقت الرصد", num(r.price));
    row(b, "السريع / المتوقع", num(r.quick) + " / " + num(r.target));
    row(b, "يُلغى عند", num(r.stop));
    row(b, "أعلى ما وصل", "+" + num(r.best));
    return b;
  }

  function home(d) {
    $("cards").replaceChildren.apply($("cards"), d.markets.map(function (m) {
      var c = el("div", "mk");
      c.appendChild(el("b", "", m.name));
      c.appendChild(el("strong", "", num(m.price)));
      row(c, "اتجاه", m.trend.text, cls(m.trend.dir));
      row(c, "لحظي", m.now.text, cls(m.now.dir));
      row(c, "زخم", m.momentum.text, cls(m.momentum.dir));
      return c;
    }));
    $("gen").textContent = "آخر تحديث: " + when(d.generated) + " · يتجدد كل 10 دقائق تقريباً";

    var p = d.premarket;
    if (!p.total) { empty($("pre"), "ما فيه رصد للحين. يوصل 7:00 نيويورك."); empty($("rows"), "السجل فاضي."); }
    else {
      var tally = el("div", "box", "الهدف السريع " + p.quick + " من " + p.total + " · المتوقع " + p.full + " من " + p.total);
      $("pre").replaceChildren(signal(p.rows[0]), tally);
      $("rows").replaceChildren.apply($("rows"), p.rows.map(signal));
    }

    if (!d.news) empty($("news"), "تعذر جلب الأخبار الحين.");
    else if (!d.news.length) empty($("news"), "ما فيه أخبار مهمة باقية هذا الأسبوع.");
    else $("news").replaceChildren.apply($("news"), d.news.map(function (n) {
      var b = el("div", "box");
      b.appendChild(el("div", "", (n.high ? "🔴 " : "🟠 ") + n.title));
      b.appendChild(el("small", "", when(n.t)));
      return b;
    }));
  }

  function gamma(g) {
    magnet = netMagnet(g);
    if (ladder) drawLadder();
    if (!g || g.empty) return empty($("gm"), "ما وصلت جاما للحين.");
    var b = el("div", "box");
    row(b, "جدار الكول", num(g.call_wall), "up");
    row(b, "جدار البوت", num(g.put_wall), "dn");
    row(b, "صفر الجاما", num(g.zg));
    if (g.updated) b.appendChild(el("small", "", "وقت البيانات: " + when(g.updated)));
    $("gm").replaceChildren(b);
  }

  var ladder = null, count = 20, magnet = null;
  /* المغناطيس من أعلى خمسة في القناة: أكبر صافي موجب (كول ناقص بوت) */
  function netMagnet(g) {
    if (!g || g.empty) return null;
    var net = {};
    (g.top_c || []).concat(g.top_p || []).forEach(function (x) { net[x[0]] = (net[x[0]] || 0) + x[1]; });
    var best = null;
    Object.keys(net).forEach(function (k) {
      if (net[k] > 0 && Math.abs(k - g.price) <= g.price * 0.01 && (best === null || net[k] > net[best])) best = k;
    });
    return best === null ? null : Number(best);
  }
  function short(v) {
    var a = Math.abs(v);
    return (v < 0 ? "−" : "+") + (a >= 1e9 ? (a / 1e9).toFixed(1) + "B" : Math.round(a / 1e6) + "M");
  }
  function half(cls, value, top) {
    var h = el("div", "half " + cls), bar = el("div", "bar"), label = el("span", "", short(value));
    bar.style.width = Math.round(Math.abs(value) / top * 62) + "%";
    if (cls === "put") h.append(label, bar); else h.append(bar, label);
    return h;
  }
  function drawLadder() {
    var d = ladder;
    if (!d) { empty($("gx"), "سلم الجاما ما وصل للحين."); $("gxTop").replaceChildren(); return; }
    var rows = d.rows.slice().sort(function (a, b) { return Math.abs(a.k - d.price) - Math.abs(b.k - d.price); })
      .slice(0, count).sort(function (a, b) { return b.k - a.k; });
    var top = Math.max.apply(null, rows.map(function (r) { return Math.max(r.c, -r.p); })) || 1;
    var out = [], placed = false;
    function priceLine() { out.push(el("div", "px", "SPX " + num(d.price))); placed = true; }
    rows.forEach(function (r) {
      if (!placed && r.k < d.price) priceLine();
      var line = el("div", "lv" + (r.k === magnet ? " magnet" : "") + (d.interest && r.k === d.interest.k ? " busy" : ""));
      line.append(half("put", r.p, top), half("call", r.c, top), el("span", "k", String(r.k)));
      out.push(line);
    });
    if (!placed) priceLine();
    $("gx").replaceChildren.apply($("gx"), out);

    var box = el("div", "box");
    function away(k) { var x = Math.round(k - d.price); return x === 0 ? "عند السعر" : (x > 0 ? "فوق" : "تحت") + " السعر " + Math.abs(x) + " نقطة"; }
    if (magnet) row(box, "🧲 المغناطيس (من القناة) " + magnet, away(magnet), "flat");
    if (d.interest) row(box, "🔥 الاهتمام " + d.interest.side + " " + d.interest.k, away(d.interest.k), "flat");
    $("gxTop").replaceChildren(box);
    $("gxNote").textContent = "انتهاء " + d.exp + " · تحديث " + when(d.generated) + " · ⚠️ تجريبي من ياهو: أعمدة البوت (الأحمر) ناقصة كثير، لا تعتمد عليها";
  }

  function get(name) {
    return fetch("data/" + name + "?t=" + Date.now()).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }
  function load() {
    market();
    get("home.json").then(home).catch(function () { empty($("pre"), "تعذر تحميل البيانات، حاول بعد دقيقة."); });
    get("gamma.json").then(gamma).catch(function () { gamma(null); });
    get("gex_ladder.json").then(function (d) { ladder = d; drawLadder(); }).catch(function () { ladder = null; drawLadder(); });
  }

  document.querySelectorAll("nav button").forEach(function (btn) {
    btn.addEventListener("click", function () {
      document.querySelectorAll("nav button, section").forEach(function (x) { x.classList.remove("on"); });
      btn.classList.add("on");
      $(btn.dataset.v).classList.add("on");
    });
  });
  document.querySelectorAll("#gxCount button").forEach(function (btn) {
    btn.addEventListener("click", function () {
      document.querySelectorAll("#gxCount button").forEach(function (x) { x.classList.remove("on"); });
      btn.classList.add("on");
      count = Number(btn.dataset.n);
      drawLadder();
    });
  });
  load();
  setInterval(load, 120000);
})();
