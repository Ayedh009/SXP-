/* بطاقة «سيناريو الافتتاح»: بطاقة اليوم، السجل الحي، واختبار آخر أسبوعين / شهر وأخطاؤه. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var L = null, B = null, range = "month";
  var NAMES = { trend: "استمرار الزخم", sweep: "سحب سيولة وارتداد", none: "لا صفقة" };
  function esc(s) { return String(s).replace(/[&<>]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]; }); }
  function n(v) { return Number(v).toLocaleString("en-US", { maximumFractionDigits: 1 }); }
  function sign(v) { return "<bdi dir='ltr' class='" + (v > 0 ? "opup" : v < 0 ? "opdn" : "") + "'>" + (v > 0 ? "+" : "") + n(v) + "</bdi>"; }
  function today(c) {
    if (!c) return "<p class='oph'>البطاقة تطلع كل يوم تداول 8:20 CST.</p>";
    var h = "<div class='opnow " + (c.side === "CALL" ? "call" : c.side === "PUT" ? "put" : "") + "'><small>" + esc(c.day) + " • " + NAMES[c.scenario] + "</small>";
    if (c.side) h += "<b dir='ltr'>SPX " + c.strike + " " + c.side + "</b><span>TP1 " + n(c.tp1) + " • TP2 " + n(c.tp2) + " • إبطال " + n(c.stop) + "</span>";
    else h += "<b>تريث</b>";
    return h + "<small>" + esc(c.why) + "</small></div>";
  }
  function stats(s) {
    var h = "<div class='opgrid'><div><small>صفقات</small><b>" + s.trades + " / " + s.days + " يوم</b></div>" +
      "<div><small>رابحة</small><b>" + (s.trades ? Math.round(s.wins / s.trades * 100) + "%" : "—") + "</b></div>" +
      "<div><small>المجموع (نقاط)</small><b>" + sign(s.points) + "</b></div>" +
      "<div><small>اتجاه صح / وقف</small><b>" + s.right_dir + " / " + s.stops + "</b></div></div>";
    Object.keys(s.groups || {}).forEach(function (k) {
      var g = s.groups[k];
      h += "<div class='oprow'><span>" + esc(k) + "</span><span>" + g[1] + " من " + g[0] + " رابحة</span>" + sign(g[2]) + "</div>";
    });
    if (s.mistakes.length) h += "<h3>الأغلاط</h3>" + s.mistakes.map(function (m) {
      return "<div class='oprow'><span>" + esc(m[0]) + "</span><b>" + m[1] + "</b></div>";
    }).join("");
    return h;
  }
  function days(rows) {
    return "<details><summary>يوم بيوم</summary>" + rows.slice().reverse().map(function (r) {
      return "<div class='oprow'><span><bdi>" + r.day.slice(5) + "</bdi> " + (r.card.side || "—") + "</span><span>" + esc(r.result.outcome) + "</span>" +
        (r.result.traded ? sign(r.result.points) : "<bdi>—</bdi>") + "</div>";
    }).join("") + "</details>";
  }
  function render() {
    var h = today(L && L.card);
    if (L && L.rows && L.rows.length) {
      var pts = 0, t = 0, w = 0;
      L.rows.forEach(function (r) { if (r.result.traded) { t++; pts += r.result.points; if (r.result.points > 0) w++; } });
      h += "<h3>السجل الحي</h3><div class='oprow'><span>" + t + " صفقة، " + w + " رابحة</span>" + sign(Math.round(pts * 10) / 10) + "</div>" + days(L.rows);
    }
    if (B) {
      h += "<h3>اختبار على أيام سابقة</h3><div class='optabs'>" +
        [["two_weeks", "أسبوعين"], ["month", "شهر"], ["all", "الكل"]].map(function (x) {
          return "<button type='button' data-r='" + x[0] + "' class='" + (range === x[0] ? "on" : "") + "'>" + x[1] + "</button>";
        }).join("") + "</div>" + stats(B[range]) + days(B.rows) +
        "<p class='oph'>بدون جاما وأخبار، والنقاط على SPX مو سعر العقد. للمقارنة: اتباع الفجوة كل يوم " + sign(Math.round(B.follow_gap.points * 10) / 10) + " نقطة.</p>";
    } else h += "<p class='oph'>نتيجة الاختبار ما وصلت للحين.</p>";
    var el = $("opBody"); el.className = ""; el.innerHTML = h;
  }
  function get(u) { return fetch(u + "?_=" + Date.now()).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }); }
  function load() {
    Promise.all([get("data/opening.json"), get("data/opening_backtest.json")]).then(function (j) { L = j[0]; B = j[1]; render(); });
  }
  $("opBody").addEventListener("click", function (e) {
    var r = e.target.getAttribute("data-r");
    if (r) { range = r; render(); }
  });
  load(); setInterval(load, 120000);
})();
