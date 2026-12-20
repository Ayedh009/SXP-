/* إعدادات اللوحة. PROXY_URL اختياري: عنوان وسيط Yahoo (انظر worker/yahoo-proxy.js) لسحب سعر الجلسة الرسمية لحظياً.
   بدونه تعمل اللوحة كاملة، لكن الجلسة الرسمية تُحدَّث من Hyperliquid بدل Yahoo (المتصفح ما يقدر يقرأ Yahoo مباشرة). */
window.DASH_CONFIG = {
  PROXY_URL: "https://odd-cell-4de3.1ps5-2025-11.workers.dev",
  HL_COIN: "xyz:SP500",
  HL_REST: "https://api.hyperliquid.xyz/info",
  HL_WS: "wss://api.hyperliquid.xyz/ws",
  DATA_URL: "data/",
  REFRESH_SECONDS: 120
};
