/* بطاقة الجاما: تقرأ data/gamma.json (آخر رسالة جاما أرسلتها للبوت) وتحدّث نفسها كل دقيقة. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var fmt = function (n) { return n == null ? "—" : Math.round(n).toLocaleString("en-US"); };
  var bn = function (n) { return (n >= 0 ? "+" : "−") + (Math.abs(n) / 1e9).toFixed(2) + " B"; };
  var G = null;

  function esc(s) { return String(s).replace(/[&<>]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]; }); }
  function side(rows, cls, title) {
    var mx = Math.max.apply(null, rows.map(function (r) { return Math.abs(r[1]); }).concat([1]));
    return "<div class='" + cls + "'><h3>" + title + "</h3>" + rows.map(function (r) {
      return "<div class='gmrow'><i style='width:" + Math.round(Math.abs(r[1]) / mx * 100) + "%'></i><span>" + fmt(r[0]) +
        "</span><span>" + (Math.abs(r[1]) >= 999.5e6 ? (Math.abs(r[1]) / 1e9).toFixed(1) + "B" : (Math.abs(r[1]) / 1e6).toFixed(0) + "M") + "</span></div>";
    }).join("") + "</div>";
  }
  function age() {
    var a = $("gmAge"); if (!G || G.empty) { a.textContent = ""; return; }
    var m = Math.max(0, Math.round((Date.now() / 1000 - G.updated) / 60));
    a.textContent = (G.source === "user" ? "من رسالتك" : G.source === "channel" ? "من القناة" : "CBOE") + " • قبل " + (m < 90 ? m + " د" : Math.round(m / 60) + " س") +
      (m > 60 ? " ⚠️ قديمة" : m > 20 ? " 🟡" : " ✅");
    a.className = "gmage" + (m > 60 ? " dead" : m > 20 ? " old" : "");
  }
  function render() {
    var el = $("gmBody"); if (!el) return;
    if (!G || G.empty) return;
    var exp = G.exp ? G.exp.replace(/-/g, "") : "";
    var read = (G.read || []).filter(function (x) { return x && x.trim(); }).map(function (x) {
      return /^(🧠|🔗|🎯|↔️|📡)/.test(x) && x.length < 22 ? "<span class='h'>" + esc(x) + "</span>" : esc(x);
    }).join("\n");
    el.innerHTML =
      "<div class='gmreg " + (G.pos ? "" : "neg") + "'>" + (G.pos ? "🟢 جاما موجبة: تماسك وارتداد" : "🔴 جاما سالبة: تسارع واختراقات") + "</div>" +
      "<div class='gmgrid'>" +
      "<div><small>السعر وقت الرسالة</small><b>" + (G.price || 0).toFixed(2) + "</b></div>" +
      "<div><small>صافي الجاما</small><b>" + bn(G.net) + "</b></div>" +
      "<div class='c'><small>جدار الكول</small><b>" + fmt(G.call_wall) + "</b></div>" +
      "<div class='p'><small>جدار البوت</small><b>" + fmt(G.put_wall) + "</b></div>" +
      "<div class='z'><small>صفر الجاما</small><b>" + (G.zg ? G.zg.toFixed(2) : "—") + "</b></div>" +
      "<div><small>المغناطيس • انتهاء " + exp + "</small><b>" + fmt(G.magnet) + "</b></div></div>" +
      "<div class='gmcols'>" + side(G.top_c || [], "c", "أعلى 5 كول") + side(G.top_p || [], "p", "أعلى 5 بوت") + "</div>" +
      (read ? "<div class='gmread'>" + read + "</div>" : "");
    age();
  }
  function load() {
    fetch("data/gamma.json?_=" + Date.now()).then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) { if (j) { G = j; render(); } }).catch(function () { /* تجاهل */ });
  }
  load(); setInterval(load, 60000); setInterval(age, 30000);
})();
