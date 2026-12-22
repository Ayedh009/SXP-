// اختبار دوال اللوحة: node tests/dashboard_lib_test.js [مجلد بيانات من المصدّر]
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const L = require("../docs/lib.js");
let n = 0;
const t = (name, f) => { f(); n++; console.log("ok -", name); };
const ts = (s) => Date.parse(s) / 1000;            // ISO مع إزاحة صريحة

t("حالة السوق", () => {
  assert.strictEqual(L.market(ts("2026-12-18T15:00:00-05:00")).state, "rth");          // الجمعة 3 م
  assert.strictEqual(L.market(ts("2026-12-18T16:30:00-05:00")).state, "eth");          // الجمعة 4:30 م: ES شغال
  assert.strictEqual(L.market(ts("2026-12-18T17:30:00-05:00")).state, "closed");       // بعد 5 م الجمعة
  assert.strictEqual(L.market(ts("2026-12-19T12:00:00-05:00")).state, "closed");       // السبت
  assert.strictEqual(L.market(ts("2026-12-20T17:00:00-05:00")).state, "closed");       // الأحد قبل 6 م
  assert.strictEqual(L.market(ts("2026-12-20T18:05:00-05:00")).state, "eth");          // الأحد 6:05 م
  assert.strictEqual(L.market(ts("2026-12-21T09:29:00-05:00")).state, "eth");
  assert.strictEqual(L.market(ts("2026-12-21T09:30:00-05:00")).state, "rth");
  assert.strictEqual(L.market(ts("2026-12-25T11:00:00-05:00")).state, "closed");       // عيد الميلاد
  assert.strictEqual(L.market(ts("2026-12-24T13:30:00-05:00")).state, "eth");          // إغلاق مبكر 1 م
  assert.strictEqual(L.market(ts("2026-12-22T17:30:00-05:00")).state, "break");
});

t("بداية الشموع", () => {
  const x = ts("2026-12-21T10:47:20-05:00");
  assert.strictEqual(L.bucket("5m", x), ts("2026-12-21T10:45:00-05:00"));
  assert.strictEqual(L.bucket("15m", x), ts("2026-12-21T10:45:00-05:00"));
  assert.strictEqual(L.bucket("3m", x), ts("2026-12-21T10:45:00-05:00"));
  assert.strictEqual(L.bucket("1h", x), ts("2026-12-21T10:30:00-05:00"));               // الجلسة :30
  assert.strictEqual(L.bucket("1h", ts("2026-12-21T03:10:00-05:00")), ts("2026-12-21T03:00:00-05:00"));   // الليل :00
  assert.strictEqual(L.bucket("4h", x), ts("2026-12-21T09:30:00-05:00"));
  assert.strictEqual(L.bucket("4h", ts("2026-12-21T14:10:00-05:00")), ts("2026-12-21T13:30:00-05:00"));
  assert.strictEqual(L.bucket("4h", ts("2026-12-21T00:30:00-05:00")), ts("2026-12-20T22:00:00-05:00"));
  assert.strictEqual(L.bucket("4h", ts("2026-12-21T07:00:00-05:00")), ts("2026-12-21T06:00:00-05:00"));
  assert.strictEqual(L.bucket("1d", x), ts("2026-12-21T09:30:00-05:00"));
});

t("الأساس والفرق بين المصدرين", () => {
  const base = [], hl = [];
  for (let i = 0; i < 20; i++) { base.push({ time: i * 300, close: 7000 + i }); hl.push({ time: i * 300, close: 6928.3 + i + (i % 2 ? 0.2 : -0.2) }); }
  assert.ok(Math.abs(L.offset(base, hl) - 71.7) < 0.3);
  hl.forEach((b, i) => { b.close += (i % 2 ? 30 : -30); });                       // غير ثابت: لا نطبقه
  assert.strictEqual(L.offset(base, hl), null);
  assert.strictEqual(L.offset(base.slice(0, 1), hl.slice(0, 1)), null);
});

t("دمج الشمعة الحية", () => {
  const s = [{ time: ts("2026-12-21T10:30:00-05:00"), open: 1, high: 2, low: 0.5, close: 1.5, value: 0 }];
  const b1 = { time: ts("2026-12-21T10:55:00-05:00"), open: 1.5, high: 3, low: 1.4, close: 2.5 };
  L.merge(s, "1h", b1);
  assert.strictEqual(s.length, 1); assert.strictEqual(s[0].high, 3); assert.strictEqual(s[0].close, 2.5); assert.strictEqual(s[0].open, 1);
  L.merge(s, "1h", { time: ts("2026-12-21T11:30:00-05:00"), open: 2.5, high: 2.6, low: 2.4, close: 2.45 });
  assert.strictEqual(s.length, 2); assert.strictEqual(s[1].open, 2.5);
  const before = s.length;
  assert.strictEqual(L.merge(s, "1d", { time: ts("2026-12-21T20:00:00-05:00"), open: 1, high: 1, low: 1, close: 1 }), null);   // ليلاً لا يلمس اليومي
  assert.strictEqual(s.length, before);
});

t("حالات المستويات", () => {
  assert.strictEqual(L.levelState("stop", 7274.7, 7300, 1).t, "حماية");
  assert.strictEqual(L.levelState("stop", 7274.7, 7270, 1).t, "ضُرب");
  assert.strictEqual(L.levelState("trail", 7277, 7270, 1).t, "مكسور");
  assert.strictEqual(L.levelState("tp", 7385, 7300, 1).t, "نشط");
  assert.strictEqual(L.levelState("tp", 7385, 7390, 1).t, "تحقق");
  assert.strictEqual(L.levelState("tp", 6800, 6790, -1).t, "تحقق");
});

t("snap", () => {
  const a = [10, 20, 30];
  assert.strictEqual(L.snap(a, 25), 20); assert.strictEqual(L.snap(a, 5), 10); assert.strictEqual(L.snap(a, 99), 30);
});

const dir = process.argv[2];
if (dir && fs.existsSync(dir)) {
  t("تطابق تعريف الشموع مع المصدّر البايثون", () => {
    for (const tf of ["5m", "15m", "1h", "4h"]) {
      const bars = JSON.parse(fs.readFileSync(path.join(dir, `candles_${tf}.json`), "utf8")).bars;
      let bad = 0;
      bars.forEach((b) => { if (L.bucket(tf, b[0]) !== b[0]) bad++; });
      assert.strictEqual(bad, 0, `${tf}: ${bad} شمعة بداية مختلفة عن bucket()`);
    }
    const d = JSON.parse(fs.readFileSync(path.join(dir, "candles_1d.json"), "utf8")).bars;
    d.forEach((b) => assert.strictEqual(L.bucket("1d", b[0]), b[0]));
  });
}
t("مؤقت إغلاق الشمعة", () => {
  const x = ts("2026-12-21T10:47:20-05:00");
  assert.strictEqual(L.nextClose("5m", x), ts("2026-12-21T10:50:00-05:00"));
  assert.strictEqual(L.nextClose("15m", x), ts("2026-12-21T11:00:00-05:00"));
  assert.strictEqual(L.nextClose("1h", x), ts("2026-12-21T11:30:00-05:00"));
  assert.strictEqual(L.nextClose("1h", ts("2026-12-21T15:40:00-05:00")), ts("2026-12-21T16:00:00-05:00"));   // آخر شمعة ساعة في الجلسة تقفل 4 م
  assert.strictEqual(L.nextClose("4h", x), ts("2026-12-21T13:30:00-05:00"));
  assert.strictEqual(L.nextClose("4h", ts("2026-12-21T14:00:00-05:00")), ts("2026-12-21T16:00:00-05:00"));
  assert.strictEqual(L.nextClose("1d", x), ts("2026-12-21T16:00:00-05:00"));
  assert.strictEqual(L.nextClose("1d", ts("2026-12-19T12:00:00-05:00")), null);
  assert.strictEqual(L.nextClose("4h", ts("2026-12-19T12:00:00-05:00")), null);
  assert.strictEqual(L.nextClose("5m", ts("2026-12-19T12:02:10-05:00")), ts("2026-12-19T12:05:00-05:00"));   // السبت: شموع Hyperliquid مستمرة
  assert.strictEqual(L.clockText(272), "04:32"); assert.strictEqual(L.clockText(3725), "1:02:05");
});
t("تعبئة الفجوة", () => {
  const t0 = ts("2026-12-21T03:00:00-05:00"), bar = (i, c) => ({ time: t0 + i * 300, open: c, high: c + 1, low: c - 1, close: c, value: 1 });
  const snap = [bar(0, 10), bar(1, 11), bar(2, 12)], five = [];
  for (let i = 0; i < 20; i++) five.push(bar(i, 100 + i));
  five.forEach((b) => { b.value = 0; });
  const out = L.fill(snap.concat([bar(19, 119)]), "5m", five, t0 + 2 * 300);      // شمعة لحظية وصلت قبل التعبئة
  assert.strictEqual(out.length, 20);
  out.forEach((b, i) => assert.strictEqual(b.time, t0 + i * 300));
  assert.strictEqual(out[0].close, 10);                                            // القديم من اللقطة ما يتغير
  assert.strictEqual(out[2].open, 12); assert.strictEqual(out[2].close, 102);
  assert.strictEqual(out[10].close, 110);
  const big = L.fill([{ time: t0, open: 10, high: 11, low: 9, close: 10 }, { time: t0 + 3600, open: 119, high: 119, low: 119, close: 119 }], "15m", five, t0);
  assert.strictEqual(big[0].open, 10); assert.strictEqual(big[0].close, 102);
  assert.strictEqual(big[4].open, 112); assert.strictEqual(big[4].close, 114);       // الشمعة الناقصة تُبنى كاملة
});
console.log(`${n} اختبار نجح`);
