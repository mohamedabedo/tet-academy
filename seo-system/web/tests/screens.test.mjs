// Screen-state tests for the v1 UI (screens 2, 4, 5, 7, 8). Each screen is checked in its
// empty, loading, error and done states against a mocked /v1 API, so the tests need no
// database. Run: node --test web/tests/*.test.mjs   (Playwright comes from renderer/node_modules,
// or set PLAYWRIGHT_MODULE to another install.)
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const web = path.resolve(here, "..");
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || path.resolve(web, "../renderer/node_modules/playwright"));

let server, base, browser;
before(async () => {
  // The same three routes FastAPI serves: /app, /app/assets/app.js, /app/assets/styles.css.
  server = http.createServer((req, res) => {
    const u = new URL(req.url, "http://x");
    const file = u.pathname === "/app" ? "index.html"
      : ({ "/app/assets/app.js": "app.js", "/app/assets/styles.css": "styles.css" })[u.pathname];
    if (!file) { res.writeHead(404); return res.end(); }
    const type = file.endsWith(".js") ? "text/javascript" : file.endsWith(".css") ? "text/css" : "text/html";
    res.writeHead(200, { "content-type": `${type}; charset=utf-8` });
    res.end(fs.readFileSync(path.join(web, file)));
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  base = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch();
});
after(async () => { await browser?.close(); server?.close(); });

// ------------------------------------------------------------------ fixtures
const ME = { id: "u1", email: "r@agency.test", name_ar: "سارة", is_reviewer: true };
const RUN_ID = "11111111-1111-4111-8111-111111111111";
const ART_ID = "22222222-2222-4222-8222-222222222222";
const VER_ID = "33333333-3333-4333-8333-333333333333";
const CLIENTS = { items: [
  { id: "c1", name_ar: "محامص أسطورة البن", brand_domain: "qharft.zid.store",
    sites: [{ id: "s1", base_url: "https://qharft.zid.store/", platform: "zid" }],
    last_run: { id: RUN_ID, status: "ready_for_review", created_at: "2026-12-17T19:50:00Z" } },
  { id: "c2", name_ar: "<img src=x onerror=alert(1)>", brand_domain: null, sites: [], last_run: null },
] };
const STAGES = ["crawl", "catalog", "render", "aivis_score", "model_analysis", "build"];
const stages = (status) => STAGES.map((key) => ({ key, status: typeof status === "function" ? status(key) : status,
  attempt: 1, finished_at: "2026-12-17T19:52:00Z", metrics: {}, error: null }));
const estimate = (over = {}) => ({ spent_usd: 0, ceiling_usd: 0.2435, budget_usd: 0.6, within_budget: true,
  steps: [{ kind: "technical_audit", prompt: "analysis" }, { kind: "content_brief", prompt: "brief" }], ...over });
function runDetail({ status = "ready_for_review", stage = "done", can_build = true, artefacts = [], error = null, est } = {}) {
  return {
    run: { id: RUN_ID, status, client_name: "محامص أسطورة البن", base_url: "https://qharft.zid.store/",
      platform: "zid", created_at: "2026-12-17T19:50:00Z", error },
    stages: stages(stage),
    evidence: { expected: 15, captured: 0, engines: ["chatgpt", "gemini", "google_ai_overview"] },
    actions: { can_cancel: ["queued", "measuring", "generating"].includes(status), can_build, can_deliver: false },
    cost_estimate: est || estimate(), artefacts,
  };
}
const ARTEFACT_ROW = { id: ART_ID, kind: "technical_audit",
  latest_version: { version: 2, status: "pending_review", build_ok: true } };
const version = (over = {}) => ({ id: VER_ID, version: 2, status: "pending_review", build_ok: true,
  build_error: null, created_at: "2026-12-20T04:46:00Z", approvals: [], ...over });
const versions = (items) => ({ artefact: { id: ART_ID, kind: "technical_audit", run_id: RUN_ID }, items });
const BODY = "<!doctype html><html dir=rtl><body><h1>التدقيق التقني</h1><script>parent.pwned=1</script></body></html>";

// ------------------------------------------------------------------ harness
const json = (body, status = 200) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
const problem = (status, code, title, detail = {}) => json({ type: "about:blank", status, code, title, detail }, status);

/** Open a page with the given /v1 handlers. A handler returns a response object, or a
 *  promise for one (used to hold a request open while the loading state is asserted). */
async function open(hash, handlers, { me = ME } = {}) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (d) => d.dismiss());
  const calls = [];
  await page.route("**/v1/**", async (route) => {
    const req = route.request();
    const u = new URL(req.url());
    const key = `${req.method()} ${u.pathname}`;
    calls.push({ key, search: u.search, body: req.postData(), headers: req.headers() });
    if (key === "GET /v1/me") return route.fulfill(json(me));
    const h = handlers[key];
    if (!h) return route.fulfill(problem(404, "not_found", "غير موجود"));
    return route.fulfill(await h(req, u));
  });
  await page.goto(`${base}/app#token=test-token`);
  if (hash) await page.evaluate((h) => { location.hash = h; }, hash);
  return { page, calls, errors };
}
function held() {
  let release;
  const gate = new Promise((r) => { release = r; });
  return { wait: (resp) => async () => { await gate; return resp; }, release: () => release() };
}
const close = async ({ page, errors }) => { assert.deepEqual(errors, [], "no page errors"); await page.close(); };

// ================================================================== shell
test("shell is RTL Arabic and the token leaves the URL", async () => {
  const t = await open(null, { "GET /v1/clients": () => json(CLIENTS) });
  const { page } = t;
  assert.equal(await page.getAttribute("html", "dir"), "rtl");
  assert.equal(await page.getAttribute("html", "lang"), "ar");
  await page.waitForSelector("table[data-state=done]");
  assert.ok(!page.url().includes("token="), "token removed from the address bar");
  const sent = t.calls.find((c) => c.key === "GET /v1/clients");
  assert.equal(sent.headers.authorization, "Bearer test-token");
  await close(t);
});

test("without a token the sign-in screen is shown and no API call is made", async () => {
  const page = await browser.newPage();
  let called = 0;
  await page.route("**/v1/**", (r) => { called++; r.fulfill(json({})); });
  await page.goto(`${base}/app#/clients`);
  await page.waitForSelector("#token");
  assert.equal(called, 0);
  await page.close();
});

// ================================================================== screen 2: clients
test("screen 2 · loading → done, crawled names are text not HTML", async () => {
  const hold = held();
  const t = await open(null, { "GET /v1/clients": hold.wait(json(CLIENTS)) });
  await t.page.waitForSelector("table[data-state=loading][aria-busy=true]");
  hold.release();
  await t.page.waitForSelector("table[data-state=done]");
  assert.equal(await t.page.locator("tr[data-client]").count(), 2);
  assert.equal(await t.page.locator("main img").count(), 0, "no element injected from a name");
  assert.ok((await t.page.textContent("tr[data-client=c2]")).includes("<img src=x onerror=alert(1)>"));
  assert.equal(await t.page.getAttribute(`tr[data-client=c1] a[href="#/runs/${RUN_ID}"]`, "href"), `#/runs/${RUN_ID}`);
  await close(t);
});

test("screen 2 · empty", async () => {
  const t = await open(null, { "GET /v1/clients": () => json({ items: [] }) });
  await t.page.waitForSelector("[data-state=empty]");
  assert.ok((await t.page.textContent("[data-state=empty] h2")).includes("أضف أول عميل"));
  await close(t);
});

test("screen 2 · error then retry", async () => {
  let n = 0;
  const t = await open(null, { "GET /v1/clients": () => (++n === 1 ? problem(500, "internal", "خطأ داخلي") : json(CLIENTS)) });
  await t.page.waitForSelector("[data-state=error][role=alert]");
  assert.ok((await t.page.textContent("[data-state=error] h2")).includes("تعذّر التحميل، أعد المحاولة"));
  await t.page.click("[data-state=error] button");
  await t.page.waitForSelector("table[data-state=done]");
  await close(t);
});

// ================================================================== screen 4: new run
test("screen 4 · loading → done, existing site submits site_id and opens the run", async () => {
  const hold = held();
  const t = await open("#/runs/new?client=c1", {
    "GET /v1/clients": hold.wait(json(CLIENTS)),
    "POST /v1/runs": () => json({ run_id: RUN_ID, status: "queued" }, 201),
    [`GET /v1/runs/${RUN_ID}`]: () => json(runDetail({ status: "queued", stage: "pending" })),
  });
  await t.page.waitForSelector(".card[data-state=loading]");
  hold.release();
  await t.page.waitForSelector("form[data-state=empty]");
  assert.equal(await t.page.inputValue("#client"), "c1");
  assert.equal(await t.page.inputValue("#site"), "s1");
  assert.ok(await t.page.locator(".url-row").isHidden());
  await t.page.click("form button[type=submit]");
  await t.page.waitForSelector(`[data-run="${RUN_ID}"]`);
  const post = t.calls.find((c) => c.key === "POST /v1/runs");
  assert.deepEqual(JSON.parse(post.body), { site_id: "s1" });
  assert.ok(post.headers["idempotency-key"], "idempotency key sent");
  await close(t);
});

test("screen 4 · invalid URL reason is explained under the field", async () => {
  const t = await open("#/runs/new?client=c2", {
    "GET /v1/clients": () => json(CLIENTS),
    "POST /v1/runs": () => problem(422, "invalid_url", "invalid url", { reason: "not_public_host" }),
  });
  await t.page.waitForSelector("form[data-state=empty]");
  assert.ok(await t.page.locator(".url-row").isVisible(), "client without sites asks for a URL");
  await t.page.click("form button[type=submit]");
  assert.equal(await t.page.textContent("#url-error"), "اكتب رابط الموقع.");
  await t.page.fill("#url", "http://localhost/");
  await t.page.click("form button[type=submit]");
  await t.page.waitForSelector("form[data-state=error]");
  assert.equal(await t.page.textContent("#url-error"), "هذا ليس موقعًا عامًا على الإنترنت.");
  assert.deepEqual(JSON.parse(t.calls.find((c) => c.key === "POST /v1/runs").body), { client_id: "c2", url: "http://localhost/" });
  await close(t);
});

test("screen 4 · an active run for the site links to it", async () => {
  const t = await open("#/runs/new?client=c1", {
    "GET /v1/clients": () => json(CLIENTS),
    "POST /v1/runs": () => problem(409, "run_already_active", "active", { run_id: RUN_ID }),
  });
  await t.page.waitForSelector("form[data-state=empty]");
  await t.page.click("form button[type=submit]");
  await t.page.waitForSelector(`#form-error a[href="#/runs/${RUN_ID}"]`);
  await close(t);
});

test("screen 4 · empty and error", async () => {
  const e = await open("#/runs/new", { "GET /v1/clients": () => json({ items: [] }) });
  await e.page.waitForSelector("[data-state=empty]");
  await close(e);
  const r = await open("#/runs/new", { "GET /v1/clients": () => problem(503, "unavailable", "الخدمة غير متاحة") });
  await r.page.waitForSelector("[data-state=error]");
  assert.ok((await r.page.textContent("[data-state=error]")).includes("الخدمة غير متاحة"));
  await close(r);
});

// ================================================================== screen 5: run
test("screen 5 · empty: queued run with no stage started", async () => {
  const t = await open(`#/runs/${RUN_ID}`, {
    [`GET /v1/runs/${RUN_ID}`]: () => json(runDetail({ status: "queued", stage: "pending", can_build: false })) });
  await t.page.waitForSelector(`[data-run="${RUN_ID}"] [data-state=empty]`);
  assert.equal(await t.page.locator("li[data-stage]").count(), 6);
  await close(t);
});

test("screen 5 · loading: a measuring run polls until it is ready", async () => {
  let n = 0;
  const hold = held();
  const t = await open(`#/runs/${RUN_ID}`, {
    [`GET /v1/runs/${RUN_ID}`]: () => (++n === 1 ? hold.wait(null)().then(() => json(runDetail({ status: "measuring",
      stage: (k) => (k === "crawl" ? "done" : k === "catalog" ? "running" : "pending"), can_build: false })))
      : json(runDetail({ status: "ready_for_review" }))),
  });
  await t.page.waitForSelector(".card[data-state=loading][aria-busy=true]");
  hold.release();
  await t.page.waitForSelector(`[data-run-status=measuring] section[data-state=loading]`);
  assert.equal(await t.page.getAttribute("li[data-stage=catalog]", "data-status"), "running");
  assert.ok(await t.page.locator("button.danger").first().isVisible(), "cancel offered while active");
  await t.page.waitForSelector("[data-run-status=ready_for_review]", { timeout: 6000 });
  await close(t);
});

test("screen 5 · error: failed stage shows its code and a retry", async () => {
  const t = await open(`#/runs/${RUN_ID}`, {
    [`GET /v1/runs/${RUN_ID}`]: () => {
      const d = runDetail({ status: "failed", can_build: false,
        stage: (k) => (k === "crawl" ? "failed" : "pending"),
        error: { stage: "crawl", code: "robots_disallowed", message: "robots.txt" } });
      d.stages[0].error = { code: "robots_disallowed", message: "robots.txt" };
      return json(d);
    },
    [`POST /v1/runs/${RUN_ID}/stages/crawl/retry`]: () => json({ ok: true }),
  });
  await t.page.waitForSelector("[data-run-status=failed] [data-state=error][role=alert]");
  assert.ok((await t.page.textContent("[data-state=error] h2")).includes("الزحف على صفحات الموقع"));
  await t.page.click("li[data-stage=crawl] button");
  await t.page.waitForFunction(() => true);
  await t.page.waitForTimeout(200);
  assert.ok(t.calls.some((c) => c.key === `POST /v1/runs/${RUN_ID}/stages/crawl/retry`));
  await close(t);
});

test("screen 5 · done: cost is shown before Build and Build sends the chosen kinds", async () => {
  const t = await open(`#/runs/${RUN_ID}`, {
    [`GET /v1/runs/${RUN_ID}`]: () => json(runDetail({ artefacts: [ARTEFACT_ROW] })),
    [`GET /v1/runs/${RUN_ID}/cost-estimate`]: (_req, u) => json(estimate({ ceiling_usd: 0.1, kinds: u.searchParams.get("kinds") })),
    [`POST /v1/runs/${RUN_ID}/build`]: () => json({ status: "generating" }, 202),
  });
  await t.page.waitForSelector("[data-run-status=ready_for_review] section[data-state=done]");
  assert.equal(await t.page.textContent("[data-testid=spent]"), "$0.00");
  assert.equal(await t.page.textContent("[data-testid=ceiling]"), "$0.24");
  assert.equal(await t.page.textContent("[data-testid=budget]"), "$0.60");
  // the figures come before the button in reading order
  const order = await t.page.evaluate(() => {
    const c = document.querySelector("[data-testid=ceiling]"), b = document.getElementById("build");
    return Boolean(c.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
  });
  assert.ok(order, "ceiling rendered before the Build button");
  await t.page.uncheck("input[value=content_brief]");
  await t.page.waitForFunction(() => document.querySelector("[data-testid=ceiling]").textContent === "$0.10");
  const est = t.calls.filter((c) => c.key === `GET /v1/runs/${RUN_ID}/cost-estimate`).pop();
  assert.equal(new URLSearchParams(est.search).get("kinds"), "technical_audit,ai_visibility");
  await t.page.click("#build");
  await t.page.waitForTimeout(200);
  const post = t.calls.find((c) => c.key === `POST /v1/runs/${RUN_ID}/build`);
  assert.deepEqual(JSON.parse(post.body), { kinds: ["technical_audit", "ai_visibility"] });
  assert.equal(await t.page.locator("tr[data-artefact=technical_audit]").count(), 1);
  assert.ok(await t.page.locator("[data-panel=artefacts] button").isDisabled(), "deliver waits for approvals");
  await close(t);
});

test("screen 5 · over budget disables Build and says why", async () => {
  const t = await open(`#/runs/${RUN_ID}`, {
    [`GET /v1/runs/${RUN_ID}`]: () => json(runDetail({ est: estimate({ ceiling_usd: 0.9, within_budget: false }) })) });
  await t.page.waitForSelector("#build");
  assert.ok(await t.page.isDisabled("#build"));
  assert.ok((await t.page.textContent("[data-panel=cost] .field-error")).includes("سقف التكلفة"));
  await close(t);
});

test("screen 5 · unknown run is a 404 message, not a crash", async () => {
  const t = await open(`#/runs/${RUN_ID}`, {});
  await t.page.waitForSelector("[data-state=error]");
  assert.ok((await t.page.textContent("[data-state=error] h2")).includes("التشغيل غير موجود"));
  await close(t);
});

// ================================================================== screens 7 + 8
const readerHandlers = (vs, extra = {}) => ({
  [`GET /v1/artefacts/${ART_ID}/versions`]: () => json(vs),
  [`GET /v1/artefacts/${ART_ID}/versions/2/body`]: () => ({ status: 200, contentType: "text/html", body: BODY }),
  [`GET /v1/artefacts/${ART_ID}/versions/2/numbers`]: () => json({ items: [
    { key: "pages_crawled", value_num: 60, unit: null, value_text: null, source_table: "crawl_runs", method: "count" },
    { key: "blocked_pages", value_num: null, value_text: "not_measured", source_table: "crawl_runs", method: "count" }] }),
  ...extra,
});

test("screen 7 · loading → done: report in a sandboxed frame, provenance on demand", async () => {
  const hold = held();
  const h = readerHandlers(versions([version()]));
  h[`GET /v1/artefacts/${ART_ID}/versions`] = hold.wait(json(versions([version()])));
  const t = await open(`#/artefacts/${ART_ID}`, h);
  await t.page.waitForSelector(".card[data-state=loading][aria-busy=true]");
  hold.release();
  await t.page.waitForSelector("iframe.doc[data-state=done]");
  assert.equal(await t.page.getAttribute("iframe.doc", "sandbox"), "", "no scripts, forms or navigation");
  const frame = t.page.frames().find((f) => f !== t.page.mainFrame());
  await frame.waitForSelector("h1");
  assert.equal(await t.page.evaluate(() => window.pwned), undefined, "report script did not run");
  assert.ok((await t.page.textContent("[data-testid=statusbar]")).includes("بانتظار المراجعة"));
  await t.page.click("details summary");
  await t.page.waitForSelector("details table");
  assert.ok((await t.page.textContent("details table")).includes("لم نقِس"));
  await close(t);
});

test("screen 7 · empty, error and 404", async () => {
  const e = await open(`#/artefacts/${ART_ID}`, readerHandlers(versions([])));
  await e.page.waitForSelector("[data-state=empty]");
  assert.ok((await e.page.textContent("[data-state=empty] h2")).includes("لم يُبنَ بعد"));
  await close(e);

  let n = 0;
  const r = await open(`#/artefacts/${ART_ID}`, readerHandlers(versions([version()]), {
    [`GET /v1/artefacts/${ART_ID}/versions`]: () => (++n === 1 ? problem(500, "internal", "خطأ") : json(versions([version()]))) }));
  await r.page.waitForSelector("[data-state=error]");
  await r.page.click("[data-state=error] button");
  await r.page.waitForSelector("iframe.doc");
  await close(r);

  const nf = await open(`#/artefacts/${ART_ID}`, {});
  await nf.page.waitForSelector("[data-state=error]");
  assert.ok((await nf.page.textContent("[data-state=error] h2")).includes("غير موجود"));
  await close(nf);

  const failed = await open(`#/artefacts/${ART_ID}`, readerHandlers(versions([version({ build_ok: false, build_error: "unbound_placeholder" })])));
  await failed.page.waitForSelector("[data-state=error]");
  assert.equal(await failed.page.locator("iframe.doc").count(), 0, "a failed build shows no text");
  assert.equal(await failed.page.locator("#reviewer-name").count(), 0, "and cannot be approved");
  await close(failed);
});

test("screen 8 · decision buttons stay disabled until a name is typed", async () => {
  const t = await open(`#/artefacts/${ART_ID}`, readerHandlers(versions([version()])));
  await t.page.waitForSelector("#reviewer-name");
  for (const d of ["approve", "request_changes", "reject"]) assert.ok(await t.page.isDisabled(`[data-decision=${d}]`), d);
  await t.page.fill("#reviewer-name", "   ");
  assert.ok(await t.page.isDisabled("[data-decision=approve]"), "spaces are not a name");
  await t.page.fill("#reviewer-name", "سارة المراجِعة");
  assert.ok(!(await t.page.isDisabled("[data-decision=approve]")));
  await t.page.fill("#reviewer-name", "");
  assert.ok(await t.page.isDisabled("[data-decision=approve]"));
  assert.equal(await t.page.locator("[data-panel=gate] input[type=checkbox]").count(), 0, "no checkbox approval");
  await close(t);
});

test("screen 8 · loading → done: approval is bound to the version and names the reviewer", async () => {
  const hold = held();
  let approved = false;
  const t = await open(`#/artefacts/${ART_ID}`, readerHandlers(versions([version()]), {
    [`GET /v1/artefacts/${ART_ID}/versions`]: () => json(versions([approved
      ? version({ status: "approved", approvals: [{ decision: "approve", reviewer_name: "سارة المراجِعة", decided_at: "2026-12-20T09:00:00Z", note: null }] })
      : version()])),
    "POST /v1/approvals": async () => { const r = await hold.wait(json({ id: "a1" }, 201))(); approved = true; return r; },
  }));
  await t.page.waitForSelector("#reviewer-name");
  await t.page.fill("#reviewer-name", "سارة المراجِعة");
  await t.page.fill("#note", "تمت المراجعة");
  await t.page.click("[data-decision=approve]");
  await t.page.waitForSelector("[data-panel=gate][data-state=loading]");
  assert.equal(await t.page.textContent("[data-decision=approve]"), "جارٍ الإرسال…");
  assert.ok(await t.page.isDisabled("[data-decision=reject]"));
  hold.release();
  await t.page.waitForSelector("[data-testid=decision][data-state=done]");
  assert.ok((await t.page.textContent("[data-testid=decision]")).includes("سارة المراجِعة"));
  assert.equal(await t.page.locator("#reviewer-name").count(), 0, "no second decision on an approved version");
  const post = t.calls.find((c) => c.key === "POST /v1/approvals");
  assert.deepEqual(JSON.parse(post.body), { artefact_version_id: VER_ID, decision: "approve",
    reviewer_name: "سارة المراجِعة", note: "تمت المراجعة" });
  assert.ok(post.headers["idempotency-key"]);
  await close(t);
});

test("screen 8 · error: the API refusal is shown and the form stays usable", async () => {
  const t = await open(`#/artefacts/${ART_ID}`, readerHandlers(versions([version()]), {
    "POST /v1/approvals": () => problem(409, "artefact_not_ready", "not ready") }));
  await t.page.waitForSelector("#reviewer-name");
  await t.page.fill("#reviewer-name", "سارة");
  await t.page.click("[data-decision=reject]");
  await t.page.waitForSelector("[data-panel=gate][data-state=error]");
  assert.equal(await t.page.textContent("[data-testid=gate-error]"), "المخرج لم يُبنَ أو توجد نسخة أحدث.");
  assert.equal(await t.page.textContent("[data-decision=reject]"), "ارفض");
  assert.ok(!(await t.page.isDisabled("[data-decision=approve]")));
  await close(t);
});

test("screen 8 · old versions and non-reviewers get no decision form", async () => {
  const older = version({ id: "v1", version: 1, status: "changes_requested",
    approvals: [{ decision: "request_changes", reviewer_name: "سارة", decided_at: "2026-12-18T09:00:00Z", note: "عدّل" }] });
  const vs = versions([version(), older]);
  const h = readerHandlers(vs, { [`GET /v1/artefacts/${ART_ID}/versions/1/body`]: () => ({ status: 200, contentType: "text/html", body: BODY }) });
  const old = await open(`#/artefacts/${ART_ID}/v/1`, h);
  await old.page.waitForSelector("[data-testid=decision]");
  assert.ok((await old.page.textContent("[data-panel=gate]")).includes("نسخة قديمة"));
  assert.equal(await old.page.locator("#reviewer-name").count(), 0);
  await close(old);

  const nr = await open(`#/artefacts/${ART_ID}`, readerHandlers(versions([version()])), { me: { ...ME, is_reviewer: false } });
  await nr.page.waitForSelector("[data-panel=gate] .hint >> nth=0");
  await nr.page.waitForSelector("iframe.doc");
  assert.ok((await nr.page.textContent("[data-panel=gate]")).includes("ليس مراجِعًا"));
  assert.equal(await nr.page.locator("#reviewer-name").count(), 0);
  await close(nr);
});

test("a slow response from the previous screen does not draw over the new one", async () => {
  const hold = held();
  const t = await open(null, {
    "GET /v1/clients": hold.wait(json(CLIENTS)),
    [`GET /v1/runs/${RUN_ID}`]: () => json(runDetail()),
  });
  await t.page.waitForSelector("table[data-state=loading]");
  await t.page.evaluate((id) => { location.hash = `#/runs/${id}`; }, RUN_ID);
  await t.page.waitForSelector(`[data-run="${RUN_ID}"]`);
  hold.release();
  await t.page.waitForTimeout(300);
  assert.equal(await t.page.locator("tr[data-client]").count(), 0);
  assert.equal(await t.page.locator(`[data-run="${RUN_ID}"]`).count(), 1);
  await close(t);
});
