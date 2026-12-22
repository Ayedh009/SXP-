/* دوال نقية للوحة (تعمل في المتصفح وفي node للاختبار). كل الأوقات unix بالثواني، والعرض بتوقيت نيويورك. */
(function (root) {
  "use strict";
  var TZ = "America/New_York";
  var HOLIDAYS = ["2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
    "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"];
  var EARLY = { "2026-11-27": 13 * 60, "2026-12-24": 13 * 60, "2027-11-26": 13 * 60 };
  var DFMT = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", weekday: "short" });

  function ny(ts) {                       // مكونات الوقت في نيويورك
    var o = {};
    DFMT.formatToParts(new Date(ts * 1000)).forEach(function (p) { o[p.type] = p.value; });
    var wd = { Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6, Sun: 0 }[o.weekday];
    return { y: +o.year, mo: +o.month, d: +o.day, h: +o.hour, mi: +o.minute, s: +o.second, wd: wd,
      date: o.year + "-" + o.month + "-" + o.day, min: +o.hour * 60 + +o.minute };
  }

  /* حالة السوق: rth = جلسة الأسهم، eth = عقود ES فقط، closed = عطلة الأسبوع أو عطلة رسمية */
  function market(ts) {
    var t = ny(ts), close = EARLY[t.date] || 16 * 60;
    var holiday = HOLIDAYS.indexOf(t.date) >= 0;
    if (t.wd >= 1 && t.wd <= 5 && !holiday && t.min >= 570 && t.min < close) return { state: "rth", open: true };
    var wkClosed = t.wd === 6 || (t.wd === 5 && t.min >= 17 * 60) || (t.wd === 0 && t.min < 18 * 60);
    if (wkClosed || holiday) return { state: "closed", open: false };
    if (t.min >= 17 * 60 && t.min < 18 * 60) return { state: "break", open: false };
    return { state: "eth", open: false };
  }

  var BOUNDS4H = [[2, 0], [6, 0], [9, 30], [13, 30], [16, 0], [18, 0], [22, 0]];

  /* بداية الشمعة التي تحوي ts لفريم tf (نفس تعريفات المصدّر البايثون). */
  function bucket(tf, ts) {
    var t = ny(ts), mins = { "3m": 3, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440 }[tf];
    var sec = ts - t.s;                                   // بداية الدقيقة
    if (tf === "3m" || tf === "5m" || tf === "15m") return sec - (t.mi % mins) * 60;
    if (tf === "1h") {
      var rth = t.wd >= 1 && t.wd <= 5 && t.min >= 570 && t.min < 16 * 60;
      var anchor = rth ? 30 : 0;                           // شموع الجلسة تبدأ :30 وشموع الليل :00
      var off = (t.mi - anchor + 60) % 60;
      return sec - off * 60;
    }
    if (tf === "4h") {
      var best = null;
      for (var back = 0; back <= 1; back++) {
        var base = sec - t.min * 60 - back * 86400;        // منتصف ليل نيويورك تقريباً (تكفي لمقارنة الفروق)
        BOUNDS4H.forEach(function (b) {
          var c = base + (b[0] * 60 + b[1]) * 60;
          if (c <= sec && (best === null || c > best)) best = c;
        });
      }
      return best;
    }
    return sec - t.min * 60 + 570 * 60;                    // يومي: 9:30 نيويورك
  }

  /* وقت إغلاق الشمعة الحالية (ثواني) أو null لو ما ينطبق (يومي/4س والسوق مقفل). */
  function nextClose(tf, ts) {
    var t = ny(ts), m = market(ts), sec = ts - t.s, close = EARLY[t.date] || 16 * 60;
    var closeTs = sec - t.min * 60 + close * 60;
    if (tf === "1d") return m.state === "rth" ? closeTs : null;
    if (tf === "4h") {
      if (m.state === "closed") return null;
      var best = null;
      for (var fw = 0; fw <= 1; fw++) {
        var base = sec - t.min * 60 + fw * 86400;
        BOUNDS4H.forEach(function (b) {
          var c = base + (b[0] * 60 + b[1]) * 60;
          if (c > ts && (best === null || c < best)) best = c;
        });
      }
      return best;
    }
    var mins = { "3m": 3, "5m": 5, "15m": 15, "1h": 60 }[tf], end = bucket(tf, ts) + mins * 60;
    if (tf === "1h" && m.state === "rth") end = Math.min(end, closeTs);
    return end;
  }

  function clockText(sec) {
    sec = Math.max(0, Math.floor(sec));
    var h = Math.floor(sec / 3600), mi = Math.floor(sec % 3600 / 60), s = sec % 60, p = function (n) { return (n < 10 ? "0" : "") + n; };
    return (h ? h + ":" : "") + p(mi) + ":" + p(s);
  }

  /* أقرب وقت شمعة ≤ ts في قائمة أوقات مرتبة. */
  function snap(times, ts) {
    var lo = 0, hi = times.length - 1, r = -1;
    while (lo <= hi) {
      var m = (lo + hi) >> 1;
      if (times[m] <= ts) { r = m; lo = m + 1; } else hi = m - 1;
    }
    return r < 0 ? times[0] : times[r];
  }

  function median(a) {
    var s = a.slice().sort(function (x, y) { return x - y; }), n = s.length;
    return n ? (n % 2 ? s[(n - 1) >> 1] : (s[n / 2 - 1] + s[n / 2]) / 2) : NaN;
  }

  /* فرق السعر بين مصدرين: median(base − hl) على الشموع المشتركة الأخيرة. null لو غير ثابت (نفس شروط البوت). */
  function offsetStats(base, hl) {
    var m = {}; hl.forEach(function (b) { m[b.time] = b.close; });
    var d = base.filter(function (b) { return m[b.time] !== undefined; }).slice(-12).map(function (b) { return b.close - m[b.time]; });
    if (!d.length) return { n: 0, hl: hl.length, base: base.length, hlLast: hl.length ? hl[hl.length - 1].time : null, baseLast: base.length ? base[base.length - 1].time : null };
    var off = median(d);
    return { n: d.length, off: +off.toFixed(2), dev: +median(d.map(function (x) { return Math.abs(x - off); })).toFixed(2), hl: hl.length };
  }
  function offset(base, hl) {
    var m = {}; hl.forEach(function (b) { m[b.time] = b.close; });
    var d = base.filter(function (b) { return m[b.time] !== undefined; }).slice(-12)
      .map(function (b) { return b.close - m[b.time]; });
    if (d.length < 2 || (d.length < 3 && Math.max.apply(null, d) - Math.min.apply(null, d) > 3)) return null;   // بعد افتتاح الأحد قد تتوفر شمعتان مشتركتان فقط
    var off = median(d), dev = median(d.map(function (x) { return Math.abs(x - off); }));
    if (Math.abs(off) > 150 || dev > 15) return null;
    return off;
  }

  /* دمج تحديث شمعة 5 دقائق (b) في شموع فريم tf. يرجع الشمعة المحدثة أو null لو ما تخص هذا الفريم. */
  function merge(series, tf, b) {
    var t0 = bucket(tf, b.time);
    if (tf === "1d" && !market(b.time).open) return null;  // اليومي من الجلسة فقط
    var last = series[series.length - 1];
    if (last && last.time === t0) {
      last.high = Math.max(last.high, b.high); last.low = Math.min(last.low, b.low); last.close = b.close;
      return last;
    }
    if (last && t0 < last.time) {                          // شمعة قديمة: نبحث عنها
      for (var i = series.length - 1; i >= 0 && series[i].time >= t0; i--) {
        if (series[i].time === t0) {
          var x = series[i]; x.high = Math.max(x.high, b.high); x.low = Math.min(x.low, b.low); return x;
        }
      }
      return null;
    }
    var nb = { time: t0, open: b.open, high: b.high, low: b.low, close: b.close, value: 0 };
    series.push(nb);
    return nb;
  }

  /* تعبئة الشموع الفايتة (بعد الرجوع للصفحة أو بعد لقطة قديمة). fives شموع لحظية صغيرة مرتبة بمعيار SPX،
     و snapLast وقت آخر شمعة في اللقطة: ما قبله يبقى كما هو، وما بعده يُبنى كاملاً من اللحظي. يرجع مصفوفة جديدة. */
  function fill(series, tf, fives, snapLast) {
    var map = {}, agg = {}, keys = [];
    series.forEach(function (b) { map[b.time] = b; });
    fives.forEach(function (b) {
      if (tf === "1d" && !market(b.time).open) return;
      var t = bucket(tf, b.time), a = agg[t];
      if (!a) { agg[t] = { time: t, open: b.open, high: b.high, low: b.low, close: b.close, value: 0 }; keys.push(t); }
      else { a.high = Math.max(a.high, b.high); a.low = Math.min(a.low, b.low); a.close = b.close; }
    });
    keys.forEach(function (t) {
      var a = agg[t], x = map[t], covered = fives[0].time <= t;
      if (snapLast && t < snapLast) { if (!x && covered) map[t] = a; return; }
      if (!x) { if (covered || t > (snapLast || 0)) map[t] = a; return; }
      if (covered && t !== snapLast) { a.value = x.value || 0; map[t] = a; return; }
      map[t] = { time: t, open: x.open, high: Math.max(x.high, a.high), low: Math.min(x.low, a.low), close: a.close, value: x.value || 0 };
    });
    return Object.keys(map).map(Number).sort(function (p, q) { return p - q; }).map(function (t) { return map[t]; });
  }

  /* حالة المستوى مقابل السعر (للوحة الجانبية). side = اتجاه الصفقة (+1 صعود). */
  function levelState(role, level, price, side) {
    var above = price >= level;
    if (role === "stop") return (side > 0 ? price <= level : price >= level) ? { t: "ضُرب", c: "bad" } : { t: "حماية", c: "bad2" };
    if (role === "trail") return (side > 0 ? price < level : price > level) ? { t: "مكسور", c: "bad" } : { t: "دعم حرج", c: "warn" };
    if (role === "trigger") return (side > 0 ? above : !above) ? { t: "تفعّل", c: "ok" } : { t: "ينتظر", c: "warn" };
    return (side > 0 ? above : !above) ? { t: "تحقق", c: "ok" } : { t: "نشط", c: "ok" };
  }

  function fmt(x, d) {
    if (x === null || x === undefined || isNaN(x)) return "—";
    return Number(x).toLocaleString("en-US", { minimumFractionDigits: d === undefined ? 2 : d, maximumFractionDigits: d === undefined ? 2 : d });
  }

  function hm(ts, withDay) {
    var t = ny(ts), p = function (n) { return (n < 10 ? "0" : "") + n; };
    return (withDay ? t.mo + "/" + t.d + " " : "") + p(t.h) + ":" + p(t.mi);
  }

  var api = { ny: ny, market: market, bucket: bucket, snap: snap, median: median, offset: offset, offsetStats: offsetStats, merge: merge, fill: fill,
    levelState: levelState, fmt: fmt, hm: hm, nextClose: nextClose, clockText: clockText, TZ: TZ };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Lib = api;
})(typeof self !== "undefined" ? self : this);
