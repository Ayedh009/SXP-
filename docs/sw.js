/* خدمة PWA: الهيكل من الكاش أولاً مع تحديث بالخلفية، والبيانات من الشبكة أولاً (وآخر نسخة عند انقطاع الاتصال). */
var V = "spx-dash-v1";
var SHELL = ["./", "index.html", "style.css", "app.js", "lib.js", "config.js", "manifest.webmanifest",
  "vendor/lightweight-charts.standalone.production.js", "icons/icon-192.png"];
self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(V).then(function (c) { return Promise.all(SHELL.map(function (u) { return c.add(u).catch(function () {}); })); })
    .then(function () { return self.skipWaiting(); }));
});
self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (ks) { return Promise.all(ks.filter(function (k) { return k !== V; }).map(function (k) { return caches.delete(k); })); })
    .then(function () { return self.clients.claim(); }));
});
self.addEventListener("fetch", function (e) {
  var r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin) return;       // Hyperliquid وغيره: مباشرة من الشبكة
  if (u.pathname.indexOf("/data/") >= 0) {
    e.respondWith(fetch(r).then(function (res) { var c = res.clone(); caches.open(V).then(function (k) { k.put(r, c); }); return res; })
      .catch(function () { return caches.match(r, { ignoreSearch: true }); }));
    return;
  }
  e.respondWith(caches.match(r, { ignoreSearch: true }).then(function (hit) {
    var net = fetch(r).then(function (res) { var c = res.clone(); caches.open(V).then(function (k) { k.put(r, c); }); return res; }).catch(function () { return hit; });
    return hit || net;
  }));
});
