/* بطاقة صفقة القاما: تقرأ data/gamma_trade.json (يكتبه البوت) وتعلّم ✅ على الهدف أول ما يوصله السعر اللحظي. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var T = null, lo = Infinity, hi = -Infinity, key = "";
  function esc(s) { return String(s).replace(/[&<>]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]; }); }
  function f(n) { return Number(n).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 }); }
  function row(cls, mark, name, sub, price) {
    return "<div class='trrow " + cls + "'><i>" + mark + "</i><span>" + name + (sub ? "<small>" + esc(sub) + "</small>" : "") +
      "</span><b>" + f(price) + "</b></div>";
  }
  function render() {
    var el = $("trBody"), st = $("trSt");
    if (!T || !T.side) return;
    var put = T.side === "PUT", age = (Date.now() / 1000 - T.updated) / 3600;
    var open = T.status === "open" && age < 3.5;
    st.textContent = T.status === "waiting" && age < 1.5 ? "⏳ بانتظار التأكيد" : open ? "● مفتوحة" : "انتهت";
    var html = "<div class='trhead " + (put ? "put" : "call") + "'><span>" + (put ? "🔴 بوت PUT" : "🟢 كول CALL") + "</span><small>" +
      (T.gamma === "-" ? "جاما سالبة" : "جاما موجبة") + " • جدار " + f(T.wall) + "</small></div>";
    html += T.status === "waiting"
      ? row("", "⏳", "لا تدخل قبل الإغلاق " + (put ? "تحت" : "فوق"), "", T.mss)
      : row("", "💵", "الدخول", T.confirmed ? "مؤكد" : "نصف الحجم", T.entry);
    T.targets.forEach(function (t, i) {
      var hit = t.hit || (open && (put ? lo <= t.price : hi >= t.price));
      html += row(hit ? "hit" : "", hit ? "✅" : "🎯", "الهدف " + (i + 1), t.name, t.price);
    });
    html += row(T.stopped ? "bad" : "", T.stopped ? "❌" : "🛑", "الوقف", T.stopped ? "ضرب الوقف" : "بإغلاق شمعة 5د", T.stop);
    if (T.status === "closed" && T.result) html += "<div class='trres'>" + esc(T.result) +
      (T.points == null ? "" : " <span dir='ltr'>" + (T.points > 0 ? "+" : "") + T.points + "</span> نقطة") + "</div>";
    el.className = ""; el.innerHTML = html;
  }
  function load() {
    fetch("data/gamma_trade.json?_=" + Date.now()).then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (t) {
      var k = t.side + t.since + t.status;
      if (k !== key) { key = k; lo = Infinity; hi = -Infinity; }          // صفقة جديدة: نبدأ العد من الآن
      T = t; render();
    }).catch(function () { });
  }
  window.addEventListener("live5", function (e) {
    var b = e.detail;
    if (!T || T.status !== "open" || b.time <= T.since) return;          // شموع ما قبل الإشارة ما تحسب
    lo = Math.min(lo, b.low); hi = Math.max(hi, b.high); render();
  });
  load(); setInterval(load, 30000);
})();
