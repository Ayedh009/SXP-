/* وسيط Yahoo مجاني (Cloudflare Workers): المتصفح ما يقدر يقرأ Yahoo مباشرة بسبب CORS.
   النشر: dash.cloudflare.com > Workers > Create > الصق هذا الملف > Deploy، ثم ضع رابط الـ Worker في docs/config.js (PROXY_URL).
   يسمح فقط برمز ^GSPC ويحدد الفريمات، فما يتحول لوسيط عام. */
const ALLOWED_SYMBOLS = ["^GSPC", "ES=F"];
const ALLOWED_INTERVALS = ["1m", "5m", "15m", "60m", "1d"];
const ALLOWED_RANGES = ["1d", "5d", "1mo"];

export default {
  async fetch(request) {
    const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET", "Cache-Control": "public, max-age=3" };
    if (request.method === "OPTIONS") return new Response(null, { headers: cors });
    const u = new URL(request.url);
    if (u.searchParams.get("cboe") === "1") {                       // سلسلة أوبشن SPX من CBOE (للسلم)
      const c = await fetch("https://cdn.cboe.com/api/global/delayed_quotes/options/_SPX.json",
        { headers: { "User-Agent": "Mozilla/5.0" }, cf: { cacheTtl: 60 } });
      return new Response(c.body, { status: c.status, headers: { ...cors, "Content-Type": "application/json", "Cache-Control": "public, max-age=60" } });
    }
    const symbol = u.searchParams.get("symbol") || "^GSPC";
    const interval = u.searchParams.get("interval") || "1m";
    const range = u.searchParams.get("range") || "1d";
    if (!ALLOWED_SYMBOLS.includes(symbol) || !ALLOWED_INTERVALS.includes(interval) || !ALLOWED_RANGES.includes(range)) {
      return new Response("bad request", { status: 400, headers: cors });
    }
    const target = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(symbol)}?interval=${interval}&range=${range}`;
    const r = await fetch(target, { headers: { "User-Agent": "Mozilla/5.0" }, cf: { cacheTtl: 3 } });
    return new Response(r.body, { status: r.status, headers: { ...cors, "Content-Type": "application/json" } });
  },
};
