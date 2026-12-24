/* بطاقة «عقل كلاود»: قواعد ثابتة تنطبق على الجاما والسعر اللحظي وصفقة القاما، وتقول وش تسوي الحين. */
(function (root) {
  "use strict";
  var NEAR = 5;
  var HOLIDAYS = ["2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
    "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"];
  var HALF = ["2026-12-24", "2027-11-26"];

  function nyTime(ms) {
    var p = {};
    new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hourCycle: "h23", year: "numeric", month: "2-digit",
      day: "2-digit", hour: "2-digit", minute: "2-digit", weekday: "short" }).formatToParts(new Date(ms))
      .forEach(function (x) { p[x.type] = x.value; });
    return { date: p.year + "-" + p.month + "-" + p.day, min: (+p.hour % 24) * 60 + +p.minute, day: p.weekday };
  }
  function f(n) { return Math.round(n).toLocaleString("en-US"); }
  function out(cls, head, lines) { return { cls: cls, head: head, lines: lines }; }

  /* G: الجاما، T: صفقة القاما أو null، price: السعر اللحظي، ms: الوقت */
  function think(G, T, price, ms) {
    var t = nyTime(ms);
    if (t.day === "Sat" || t.day === "Sun" || HOLIDAYS.indexOf(t.date) >= 0)
      return out("wait", "😴 السوق مقفل", ["ما فيه قرار اليوم."]);
    if (!G || G.empty || !G.call_wall || !G.put_wall || ms / 1000 - G.updated > 3600)
      return out("wait", "⏸️ ما أدخل", ["بيانات القاما ناقصة أو أقدم من ساعة."]);
    var cw = G.call_wall, pw = G.put_wall, p = price || G.price;
    var pos = G.zg ? p >= G.zg : !!G.pos;
    var regime = pos ? "جاما موجبة: أتوقع ارتداد من الجدران وآخذ الربح بدري." : "جاما سالبة: الاختراق وارد، ما أدخل إلا بعد تأكيد كسر الهيكل.";
    var levels = "جدار البوت " + f(pw) + " • جدار الكول " + f(cw);
    if (HALF.indexOf(t.date) >= 0)
      return out("wait", "✋ اليوم ما أتداول", ["السوق يقفل بدري والسيولة ضعيفة.", levels]);
    if (t.min < 570 || t.min >= 960)
      return out("wait", "👀 أتفرج (خارج وقت السوق)", ["أجهز المستويات: " + levels, regime]);
    var age = T && T.side ? (ms / 1000 - T.updated) / 3600 : 99;
    if (T && T.status === "open" && age < 3.5) {
      var goal = (T.targets || []).filter(function (x) { return !x.hit; })[0];
      return out(T.side === "PUT" ? "put" : "call", "📌 صفقة " + (T.side === "PUT" ? "بوت" : "كول") + " مفتوحة: ألتزم بالخطة",
        ["الوقف " + f(T.stop) + " بإغلاق شمعة 5د، وما أحركه بعيد.",
          goal ? "الهدف الجاي " + f(goal.price) + "، وعند الهدف الأول أبيع النصف." : "الأهداف تحققت، أحمي الربح."]);
    }
    if (t.min > 930 && !(T && T.status === "open" && age < 3.5))
      return out("wait", "✋ ما أدخل صفقة جديدة", ["بعد 3:30 بنيويورك ما أفتح شي.", levels]);
    if (t.min < 585) return out("wait", "⏳ أنتظر", ["أول ربع ساعة ما أدخل فيه.", levels]);
    if (T && T.status === "waiting" && age < 1.5)
      return out("watch", "⏳ أنتظر التأكيد", ["ما أدخل قبل إغلاق الشمعة " + (T.side === "PUT" ? "تحت " : "فوق ") + f(T.mss) + ".", regime]);
    if (Math.abs(p - cw) <= NEAR)
      return out("watch", "👁 عند جدار الكول: أراقب بوت", ["أنتظر كنس فوق " + f(cw) + " ورجوع بإغلاق 5د.", regime]);
    if (Math.abs(p - pw) <= NEAR)
      return out("watch", "👁 عند جدار البوت: أراقب كول", ["أنتظر كنس تحت " + f(pw) + " ورجوع بإغلاق 5د.", regime]);
    if (p > cw || p < pw)
      return out("wait", "✋ السعر خارج الجدران", [pos ? "ما ألاحق، أنتظر رجوعه داخل " + levels : "ما أعاكس الاختراق.", regime]);
    return out("wait", "✋ وسط النطاق: ما أدخل", ["باقي لجدار الكول " + f(cw - p) + " نقطة، ولجدار البوت " + f(p - pw) + " نقطة.", regime]);
  }

  if (typeof module !== "undefined" && module.exports) { module.exports = { think: think }; return; }

  var G = null, T = null, price = null;
  function render() {
    var el = root.document.getElementById("brBody");
    if (!el || !G) return;
    var r = think(G, T, price, Date.now());
    var html = "<div class='brhead " + r.cls + "'></div>" + r.lines.map(function () { return "<p></p>"; }).join("") +
      "<div class='brrules'>قواعدي: مخاطرة 1 إلى 2% • أوقف بعد خسارتين • تجربة بعقد واحد لين 30 صفقة.<br>قواعد ثابتة وغير مختبرة، مو توصية.</div>";
    el.className = ""; el.innerHTML = html;
    el.querySelector(".brhead").textContent = r.head;
    el.querySelectorAll("p").forEach(function (n, i) { n.textContent = r.lines[i]; });
  }
  function get(url) { return fetch(url + "?_=" + Date.now()).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }); }
  function load() {
    Promise.all([get("data/gamma.json"), get("data/gamma_trade.json")]).then(function (j) {
      if (j[0]) G = j[0];
      T = j[1]; render();
    });
  }
  root.addEventListener("live5", function (e) { price = e.detail.close; render(); });
  load(); root.setInterval(load, 30000);
})(typeof window !== "undefined" ? window : this);
