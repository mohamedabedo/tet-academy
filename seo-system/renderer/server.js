// Renderer service: JS-rendered DOM + network counters for the render-gap stage.
// A separate process (blueprint 7.2): browsers eat memory and must never take the API down.
//
// POST /render {url, user_agent, timeout_ms?}
//   -> {status, final_url, html, requests, failed_requests, bytes, bytes_note}
// GET  /health -> {ok: true}
//
// The worker only sends URLs it has already cleared against robots.txt. The
// renderer never retries a challenge page or solves anything: a 403/429/503 is
// returned as-is.
"use strict";
const http = require("node:http");
const { chromium } = require("playwright");

const PORT = Number(process.env.RENDERER_PORT || 3100);
const MAX_BODY = 64 * 1024;
const MAX_CONCURRENT = Number(process.env.RENDERER_CONCURRENCY || 2);
let browser = null;
let active = 0;

async function getBrowser() {
  if (!browser || !browser.isConnected()) {
    browser = await chromium.launch({
      executablePath: process.env.CHROMIUM_PATH || undefined,
      args: ["--no-sandbox", "--disable-dev-shm-usage"],
    });
  }
  return browser;
}

async function render({ url, user_agent, timeout_ms = 30000 }) {
  const b = await getBrowser();
  const context = await b.newContext({ userAgent: user_agent, locale: "ar", javaScriptEnabled: true });
  const page = await context.newPage();
  let requests = 0, failed = 0, bytes = 0;
  const cdp = await context.newCDPSession(page);
  await cdp.send("Network.enable");
  cdp.on("Network.loadingFinished", (e) => { bytes += e.encodedDataLength || 0; });
  page.on("request", () => { requests += 1; });
  page.on("requestfailed", () => { failed += 1; });
  try {
    let resp;
    try {
      resp = await page.goto(url, { waitUntil: "networkidle", timeout: timeout_ms });
    } catch (e) {
      // networkidle never settles on chatty pages: fall back to what has loaded.
      resp = await page.goto(url, { waitUntil: "load", timeout: timeout_ms });
    }
    await page.waitForTimeout(500);
    const html = await page.content();
    const notes = [];
    if (failed) notes.push(`failed_requests=${failed}`);
    return {
      status: resp ? resp.status() : null,
      final_url: page.url(),
      html,
      requests,
      failed_requests: failed,
      bytes,
      bytes_note: notes.length ? notes.join("; ") : null,
    };
  } finally {
    await context.close();
  }
}

function send(res, code, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(code, { "content-type": "application/json", "content-length": Buffer.byteLength(body) });
  res.end(body);
}

const server = http.createServer((req, res) => {
  if (req.method === "GET" && req.url === "/health") return send(res, 200, { ok: true });
  if (req.method !== "POST" || req.url !== "/render") return send(res, 404, { error: "not_found" });
  if (active >= MAX_CONCURRENT) return send(res, 429, { error: "busy" });
  let raw = "";
  req.on("data", (c) => { raw += c; if (raw.length > MAX_BODY) req.destroy(); });
  req.on("end", async () => {
    let input;
    try { input = JSON.parse(raw); } catch { return send(res, 400, { error: "invalid_json" }); }
    if (!/^https?:\/\//.test(input.url || "") || !input.user_agent) {
      return send(res, 400, { error: "url and user_agent are required" });
    }
    active += 1;
    try { send(res, 200, await render(input)); }
    catch (e) { send(res, 502, { error: "render_failed", detail: String(e && e.message || e) }); }
    finally { active -= 1; }
  });
});

server.listen(PORT, () => console.log(`renderer listening on :${PORT}`));
for (const sig of ["SIGINT", "SIGTERM"]) {
  process.on(sig, async () => { if (browser) await browser.close(); process.exit(0); });
}
