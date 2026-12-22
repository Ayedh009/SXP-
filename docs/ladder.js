/* سلم الأسعار + السيولة اللحظية + بطاقة الخطة + اتجاه الجلسة. تقرأ data/levels.json وتتحدث كل 30 ثانية. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var D = null, tab = "liq";
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function f1(n) { return n == null ? "—" : Number(n).toLocaleString("en-US", { maximumFractionDigits: 1 }); }
  function money(v) {
    var a = Math.abs(v), s = v < 0 ? "−" : "+";
    if (a >= 1e9) return s + (a / 1e9).toFixed(2) + "B";
    if (a >= 1e6) return s + Math.round(a / 1e6) + "M";
    if (a >= 1e3) return s + Math.round(a / 1e3) + "K";
    return s + Math.round(a);
  }
  function price() { var t = $("px") && parseFloat($("px").textContent.replace(/,/g, "")); return isFinite(t) ? t : (D && D.price); }

  function chips() {
    var el = $("dirbar"), c = D && D.ladder && D.ladder.chips, sc = D && D.scen;
    if (!c) { el.style.display = "none"; return; }
    el.style.display = "";
    var order = ["M5", "M15", "M30", "H1"];
    var vt = sc && sc.trend ? sc.trend : (D.trend || {});
    var html = "<span class='dl'>اتجاه الجلسة</span><span class='ch " + (D.trend && D.trend.dir < 0 ? "put" : D.trend && D.trend.dir > 0 ? "call" : "flat") + "'>" + esc(D.trend ? D.trend.label : "—") + "</span>";
    order.forEach(function (k) {
      var v = c[k]; if (!v) return;
      html += "<span class='ch " + (v[0] === "CALL" ? "call" : v[0] === "PUT" ? "put" : "flat") + "'><b>" + k + "</b> " + v[0] + (v[1] ? " " + v[1] : "") + "</span>";
    });
    el.innerHTML = html;
  }
  function badge() {
    var b = $("sigBadge"), sc = D && D.scen, call = 0, put = 0;
    if (sc && sc.votes) sc.votes.forEach(function (v) { if (v.v > 0) call++; else if (v.v < 0) put++; });
    var dir = D && D.trend ? D.trend.dir : 0;
    var side = call > put ? 1 : put > call ? -1 : dir;
    b.className = "badge sig " + (side > 0 ? "ok" : side < 0 ? "bad" : "");
    b.textContent = side > 0 ? "ترشيح كول (CALL)" : side < 0 ? "ترشيح بوت (PUT)" : "محايد";
  }
  function bar(label, pct, cls) { return "<div class='lbl'><span>" + label + "</span><b>" + pct + "%</b></div>"; }
  function liqBar() {
    var l = D && D.ladder, el = $("lbBody");
    if (!l || l.call_pct == null) { el.textContent = "بيانات الأوبشن غير متوفرة حالياً."; return; }
    el.className = "";
    el.innerHTML = "<div class='share'><i class='c' style='width:" + l.call_pct + "%'></i><i class='p' style='width:" + l.put_pct + "%'></i></div>" +
      "<div class='sharel'><span class='cg'>CALL " + l.call_pct + "%</span><span class='pr'>PUT " + l.put_pct + "%</span></div>";
  }
  function planCard() {
    var sc = D && D.scen, el = $("planBody"); if (!sc) { el.textContent = "لا توجد خطة حالياً."; return; }
    el.className = "";
    var call = 0, put = 0; (sc.votes || []).forEach(function (v) { if (v.v > 0) call++; else if (v.v < 0) put++; });
    var side = call > put ? "call" : put > call ? "put" : null, p = side && sc.plans && sc.plans[side];
    var px = price(), h = "";
    h += "<div class='fc " + (side === "put" ? "pr" : "cg") + "'>" + (side ? (side === "call" ? "صعود CALL" : "هبوط PUT") : "محايد") +
      (p ? " — نراقب " + f1(p.level) : "") + "</div>";
    if (p) h += "<div class='cond'>نحتاج ثبات السعر " + (side === "call" ? "فوق " : "تحت ") + f1(p.level) + " • الأهداف " + f1(p.t1) + " / " + f1(p.t2) + " • الوقف " + f1(p.stop) + "</div>";
    h += "<div class='chk'>" + (sc.votes || []).map(function (v) {
      return "<span class='" + (v.v > 0 ? "y" : v.v < 0 ? "n" : "z") + "'>" + esc(v.name) + " " + (v.v > 0 ? "✓" : v.v < 0 ? "✗" : "–") + "</span>";
    }).join("") + "</div>";
    var up = sc.ups && sc.ups[0], dn = sc.downs && sc.downs[0];
    if (up && dn && px) {
      var pct = Math.max(0, Math.min(100, (px - dn.price) / (up.price - dn.price) * 100));
      h += "<div class='rng'><div class='rl'><span>" + esc(dn.name) + " " + f1(dn.price) + "</span><span>" + esc(up.name) + " " + f1(up.price) + "</span></div>" +
        "<div class='rb'><i style='right:" + (100 - pct) + "%'></i></div></div>";
    }
    var L = D.ladder || {};
    if (L.adx != null || L.rsi != null) {
      var buy = call >= put;
      h += "<div class='ts'><div class='tiles'><div><small>ADX</small><b>" + (L.adx == null ? "—" : Math.round(L.adx)) + "</b></div><div><small>RSI</small><b>" + (L.rsi == null ? "—" : Math.round(L.rsi)) + "</b></div></div><div class='verdict'>" +
        (L.adx != null && L.adx < 20 ? "الاتجاه ضعيف — السوق عرضي" : buy ? "المشترون مسيطرون — ميل للشراء (CALL)" : "البائعون مسيطرون — ميل للبيع (PUT)") + "</div></div>";
    }
    el.innerHTML = h;
  }
  function ladder() {
    var el = $("ladder"), l = D && D.ladder && D.ladder.tabs;
    if (!l) { el.innerHTML = "<div class='hint'>بيانات الأوبشن (CBOE) غير متوفرة حالياً.</div>"; $("ladNote").textContent = ""; return; }
    var rows = l[tab] || [], mx = 1, px = price(), near = null;
    rows.forEach(function (r) { mx = Math.max(mx, r[1], -r[2]); if (px != null && (near === null || Math.abs(r[0] - px) < Math.abs(near - px))) near = r[0]; });
    var lv = {}; ((D.levels || []).concat(D.keys || [])).forEach(function (x) {
      if (x && x.price != null) { var k = Math.round(x.price / 5) * 5; (lv[k] = lv[k] || []).push((x.label || x.name || x.id || "").split(" : ")[0]); }
    });
    el.innerHTML = rows.map(function (r) {
      var cw = Math.round(r[1] / mx * 50), pw = Math.round(-r[2] / mx * 50);
      return "<div class='lr" + (r[0] === near ? " cur" : "") + "'><span class='k'>" + r[0] + "</span><div class='mid'>" +
        "<div class='bars'><i class='p' style='width:" + pw + "%'></i><i class='c' style='width:" + cw + "%'></i></div>" +
        "<div class='n'><b class='cg'>" + money(r[1]) + "</b><b class='pr'>" + money(r[2]) + "</b><b class='" + (r[3] >= 0 ? "cg" : "pr") + "'>" + money(r[3]) + "</b>" +
        (lv[r[0]] ? "<em>" + esc(lv[r[0]].slice(0, 2).join(" • ")) + "</em>" : "") + "</div></div></div>";
    }).join("");
    $("ladNote").textContent = "انتهاء " + D.ladder.exp + " • بيانات CBOE متأخرة ~15 دقيقة • " + (tab === "liq" ? "السيولة = العقود المفتوحة × سعر العقد" : tab === "gex" ? "تعرض الجاما بالدولار" : "حجم التداول × سعر العقد");
  }
  function hz() {
    var el = $("hzBody"), st = $("hzSt"); if (!el) return;
    var n = new Date(new Date().toLocaleString("en-US", { timeZone: "America/New_York" })), m = n.getHours() * 60 + n.getMinutes(), wd = n.getDay();
    var open = wd >= 1 && wd <= 5 && m >= 900 && m < 960, left = 960 - m;
    st.textContent = open ? "🟢 النافذة مفتوحة • باقي " + left + " د" : "⚪ تفتح 3:00 م نيويورك حتى 4:00";
    st.className = "gmage" + (open ? "" : " old");
    var h = D && D.ladder && D.ladder.hz, sc = D && D.scen, call = 0, put = 0;
    if (sc && sc.votes) sc.votes.forEach(function (v) { if (v.v > 0) call++; else if (v.v < 0) put++; });
    var side = call > put ? "call" : put > call ? "put" : null;
    if (!h) { el.className = "hint"; el.textContent = "بيانات العقود غير متوفرة بعد (تظهر بعد تحديث الـ Worker)."; return; }
    el.className = "";
    var px = price(), out = "<div class='cond'>عقود 0DTE رخيصة خارج المال (≤ 3$): إما تربح كثيراً أو تخسر الكل. الاتجاه المرجّح: <b class='" + (side === "put" ? "pr" : "cg") + "'>" + (side === "put" ? "PUT" : side === "call" ? "CALL" : "محايد") + "</b></div>";
    ["call", "put"].forEach(function (sd) {
      var rows = h[sd] || []; if (!rows.length) return;
      out += "<div class='hzs " + (sd === "put" ? "pr" : "cg") + "'>" + (sd === "call" ? "CALL" : "PUT") + (sd === side ? " ⭐" : "") + "</div>" + rows.map(function (c) {
        var hit = px != null && (sd === "call" ? px >= c.be : px <= c.be);
        return "<div class='hzr" + (hit ? " hit" : "") + "'><b>" + c.k + "</b><span>سعر " + c.px.toFixed(2) + "</span><span>تعادل " + f1(c.be) + "</span><span>يبعد " + f1(c.dist) + " نقطة</span></div>";
      }).join("");
    });
    out += "<small class='hint'>مخاطرة عالية: ممكن تخسر 100% من قيمة العقد. السعر من CBOE متأخر ~15 دقيقة، فتأكد منه في منصتك قبل الدخول. ليست توصية.</small>";
    el.innerHTML = out;
  }
  function all() { hz(); chips(); badge(); liqBar(); planCard(); ladder(); }
  function load() {
    fetch("data/levels.json?_=" + Math.floor(Date.now() / 60000)).then(function (r) { return r.json(); })
      .then(function (j) { D = j; all(); }).catch(function () { });
  }
  document.addEventListener("DOMContentLoaded", function () {
    $("ltabs").addEventListener("click", function (e) {
      var t = e.target.dataset && e.target.dataset.t; if (!t) return; tab = t;
      [].forEach.call($("ltabs").children, function (b) { b.classList.toggle("on", b.dataset.t === t); }); ladder();
    });
  });
  function hero() {
    var g = function (i) { return $(i); };
    if (!g("hPx")) return;
    g("hPx").textContent = g("px").textContent; g("hChg").textContent = g("chg").textContent; g("hChg").className = g("chg").className;
    g("hTf").textContent = g("tfName").textContent; if (g("sigBadge").textContent === "—") badge();
    g("hSig").className = g("sigBadge").className; g("hSig").textContent = g("sigBadge").textContent;
  }
  document.addEventListener("DOMContentLoaded", function () { $("hPop").onclick = function () { $("popBtn").click(); }; });
  setInterval(hero, 800);
  load(); setInterval(load, 30000); setInterval(function () { if (D) { planCard(); ladder(); hz(); } }, 5000);
})();
