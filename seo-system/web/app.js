// SEO platform UI, v1: screens 2, 4, 5, 7, 8 (blueprint 4). RTL Arabic, no build step.
// Every screen has four states: empty / loading / error / done. Text from the API or from
// crawled sites is always inserted as text nodes, never as HTML.

// ------------------------------------------------------------------ auth
const TOKEN_KEY = "seo_token";
(function takeTokenFromHash() {
  const m = location.hash.match(/[#&]token=([^&]+)/);
  if (m) {
    sessionStorage.setItem(TOKEN_KEY, decodeURIComponent(m[1]));
    history.replaceState(null, "", location.pathname + "#/clients");
  }
})();
const token = () => sessionStorage.getItem(TOKEN_KEY);

// ------------------------------------------------------------------ labels
export const RUN_STATUS = {
  queued: ["في الانتظار", "muted"], measuring: ["جارٍ القياس", "info"],
  awaiting_evidence: ["بانتظار إجابات المحركات", "warn"], generating: ["جارٍ البناء", "info"],
  ready_for_review: ["جاهز للمراجعة", "info"], delivered: ["تم التسليم", "ok"],
  failed: ["فشل", "bad"], canceled: ["أُلغي", "muted"],
};
const STAGE = {
  crawl: "الزحف على صفحات الموقع", catalog: "تحليل الصفحات وقواعد الفحص",
  render: "العرض في متصفح حقيقي", aivis_score: "تقييم إجابات محركات الذكاء الاصطناعي",
  model_analysis: "صياغة التحليل والبريف (نموذج لغوي)", build: "بناء التقارير",
};
const STAGE_STATUS = {
  pending: ["لم تبدأ", "muted"], running: ["جارية", "info"], done: ["اكتملت", "ok"],
  failed: ["فشلت", "bad"], skipped: ["تُخطّيت", "muted"], awaiting_input: ["بانتظار إجابات", "warn"],
};
export const KIND = {
  technical_audit: "التدقيق التقني", ai_visibility: "الظهور في محركات الذكاء الاصطناعي",
  content_brief: "بريف المحتوى", drafted_section: "قسم مكتوب", client_summary: "ملخص العميل",
};
const VERSION_STATUS = {
  pending_review: ["بانتظار المراجعة", "warn"], approved: ["مُوافَق عليه", "ok"],
  rejected: ["مرفوض", "bad"], changes_requested: ["مطلوب تعديلات", "warn"],
};
const SKIP_REASON = {
  provider_not_configured: "لم يُضبط مفتاح النموذج اللغوي؛ التقارير المقاسة بُنيت بدون قسم التحليل والبريف.",
  "no model-written kind requested": "لم يُطلب أي مخرج يكتبه النموذج.",
};
const URL_REASON = {
  scheme_or_host: "اكتب رابطًا كاملًا يبدأ بـ https:// ومعه اسم الموقع.",
  not_public_host: "هذا ليس موقعًا عامًا على الإنترنت.",
  ip_address: "استخدم اسم الموقع، لا عنوان IP.",
  credentials_in_url: "احذف اسم المستخدم وكلمة المرور من الرابط.",
};
const ENGINES = { chatgpt: "ChatGPT", gemini: "Gemini", google_ai_overview: "Google AI Overviews" };

// ------------------------------------------------------------------ dom helpers
export function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const tag = ([text, cls]) => h("span", { class: `tag ${cls}` }, text);
const ltr = (t) => h("bdi", { class: "ltr", dir: "ltr" }, t);
const fmtTime = (iso) => iso ? new Intl.DateTimeFormat("ar", {
  dateStyle: "medium", timeStyle: "short", numberingSystem: "latn" }).format(new Date(iso)) : "—";
const usd = (v) => "$" + Number(v || 0).toFixed(Number(v) && Number(v) < 0.01 ? 4 : 2);
const view = () => document.getElementById("view");
function show(...nodes) { const v = view(); v.replaceChildren(...nodes); }

function stateBox(kind, title, text, ...actions) {
  return h("section", { class: `state ${kind}`, "data-state": kind, role: kind === "error" ? "alert" : null },
    h("h2", {}, title), text ? h("p", { class: "sub" }, text) : null, h("div", { class: "row", style: "justify-content:center" }, ...actions));
}
const errorState = (err, retry) => stateBox("error", "تعذّر التحميل، أعد المحاولة",
  err?.title ? `${err.title}` : "حدث خطأ في الاتصال.",
  h("button", { class: "btn", onclick: retry }, "أعد المحاولة"));

// ------------------------------------------------------------------ api
export class Problem extends Error {
  constructor(status, body) {
    super(body?.title || `HTTP ${status}`);
    Object.assign(this, { status, code: body?.code || "network", title: body?.title, detail: body?.detail || {} });
  }
}
export async function api(path, { method = "GET", body, idempotent = false, raw = false } = {}) {
  const headers = { Authorization: `Bearer ${token()}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (idempotent) headers["Idempotency-Key"] = crypto.randomUUID();
  let resp;
  try {
    resp = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch (e) {
    throw new Problem(0, { title: "تعذّر الاتصال بالخادم", code: "network" });
  }
  if (!resp.ok) {
    let data = null;
    try { data = await resp.json(); } catch { /* not json */ }
    throw new Problem(resp.status, data);
  }
  return raw ? resp : resp.json();
}

// ------------------------------------------------------------------ router
const routes = [
  [/^#\/clients\/?$/, clientsScreen],
  [/^#\/runs\/new(?:\?client=([\w-]+))?$/, newRunScreen],
  [/^#\/runs\/([\w-]+)$/, runScreen],
  [/^#\/artefacts\/([\w-]+)(?:\/v\/(\d+))?$/, artefactScreen],
];
let timer = null;
let me = null;
// Each navigation gets a number; a screen whose request returns after the user has moved on
// must not draw over the new screen.
let nav = 0;
const stale = (n) => n !== nav;
async function route() {
  clearTimeout(timer);
  nav++;
  if (!token()) return show(tokenScreen());
  const hash = location.hash || "#/clients";
  for (const [re, fn] of routes) {
    const m = hash.match(re);
    if (m) { await fn(...m.slice(1)); view().focus(); return; }
  }
  location.hash = "#/clients";
}
window.addEventListener("DOMContentLoaded", async () => {
  if (token()) {
    try {
      me = await api("/v1/me");
      document.getElementById("whoami").replaceChildren(
        h("span", {}, me.name_ar || me.email), " · ",
        tag(me.is_reviewer ? ["مراجِع", "ok"] : ["بدون صلاحية مراجعة", "muted"]));
    } catch (e) {
      if (e.status === 401) { sessionStorage.removeItem(TOKEN_KEY); }
    }
  }
  // Listen for navigation only now: the first route() reads whatever the hash is by then,
  // so a link followed while /v1/me loads is not drawn twice.
  window.addEventListener("hashchange", route);
  route();
});

function tokenScreen() {
  // Screen 1 (login) is v2. In v1 the agency issues a link with a token (seo_app.cli issue-token).
  const input = h("input", { type: "text", id: "token", dir: "ltr", autocomplete: "off" });
  return h("section", { class: "card", style: "max-width:560px;margin:40px auto" },
    h("h1", {}, "الدخول"),
    h("p", { class: "sub" }, "افتح الرابط الذي أرسله لك مسؤول الوكالة، أو الصق رمز الدخول هنا."),
    h("label", { for: "token" }, "رمز الدخول"), input,
    h("div", { class: "row", style: "margin-top:14px" },
      h("button", { class: "btn", onclick: () => {
        if (input.value.trim()) { sessionStorage.setItem(TOKEN_KEY, input.value.trim()); location.reload(); }
      } }, "دخول")));
}

// ================================================================== screen 2: clients
export async function clientsScreen() {
  const head = [h("h1", {}, "العملاء"), h("p", { class: "sub" }, "كل عميل ومواقعه وحالة آخر تشغيل.")];
  const skeleton = h("table", { class: "skeleton", "data-state": "loading", "aria-busy": "true" },
    h("tr", {}, ["العميل", "الموقع", "آخر تشغيل", ""].map((t) => h("th", {}, t))),
    [1, 2, 3].map(() => h("tr", {}, [1, 2, 3, 4].map(() => h("td", {}, h("div"))))));
  const n = nav;
  show(...head, skeleton);
  let data;
  try { data = await api("/v1/clients"); } catch (e) { return stale(n) || show(...head, errorState(e, clientsScreen)); }
  if (stale(n)) return;
  if (!data.items.length) {
    return show(...head, stateBox("empty", "أضف أول عميل",
      "لا يوجد عملاء بعد. إضافة عميل من الواجهة (الشاشة 3) تأتي في الإصدار التالي؛ حاليًا يضيفه مسؤول الوكالة بأمر واحد.",
      h("code", { class: "mono", dir: "ltr" }, "python -m seo_worker.cli seed-client …"),
      h("a", { class: "btn", href: "#/runs/new" }, "أضف أول عميل")));
  }
  const rows = data.items.map((c) => h("tr", { "data-client": c.id },
    h("td", {}, h("strong", {}, c.name_ar), c.brand_domain ? h("div", { class: "hint" }, ltr(c.brand_domain)) : null),
    h("td", {}, c.sites.length ? c.sites.map((s) => h("div", {}, ltr(s.base_url), " ",
      s.platform ? tag([s.platform, "muted"]) : null)) : tag(["بلا موقع", "muted"])),
    h("td", {}, c.last_run
      ? h("a", { href: `#/runs/${c.last_run.id}` }, tag(RUN_STATUS[c.last_run.status] || [c.last_run.status, "muted"]),
        " ", h("span", { class: "hint" }, fmtTime(c.last_run.created_at)))
      : h("span", { class: "hint" }, "لم يُشغَّل بعد")),
    h("td", {}, h("a", { class: "btn secondary", href: `#/runs/new?client=${c.id}` }, "تشغيل جديد"))));
  show(...head, h("table", { "data-state": "done" },
    h("tr", {}, ["العميل", "الموقع", "آخر تشغيل", ""].map((t) => h("th", {}, t))), rows));
}

// ================================================================== screen 4: new run
export async function newRunScreen(clientId) {
  const head = [h("h1", {}, "تشغيل جديد"),
    h("p", { class: "sub" }, "فحص موقع عميل وقياس ظهوره، ثم بناء تقارير تُراجَع قبل التسليم.")];
  show(...head, h("div", { class: "card", "data-state": "loading", "aria-busy": "true" }, h("div", { class: "sk" })));
  const n = nav;
  let clients;
  try { clients = (await api("/v1/clients")).items; } catch (e) { return stale(n) || show(...head, errorState(e, () => newRunScreen(clientId))); }
  if (stale(n)) return;
  if (!clients.length) {
    return show(...head, stateBox("empty", "لا يوجد عميل لتشغيله", "أضف عميلًا أولًا.", h("a", { class: "btn", href: "#/clients" }, "العملاء")));
  }
  const clientSel = h("select", { id: "client" }, clients.map((c) => h("option", { value: c.id, selected: c.id === clientId }, c.name_ar)));
  const siteSel = h("select", { id: "site" });
  const urlIn = h("input", { type: "url", id: "url", dir: "ltr", placeholder: "https://store.example.com/", autocomplete: "off" });
  const urlErr = h("div", { class: "field-error", id: "url-error", role: "alert" });
  const formErr = h("div", { class: "field-error", id: "form-error", role: "alert" });
  const submit = h("button", { class: "btn", type: "submit" }, "ابدأ التشغيل");
  const fillSites = () => {
    const c = clients.find((x) => x.id === clientSel.value);
    siteSel.replaceChildren(...c.sites.map((s) => h("option", { value: s.id }, s.base_url)),
      h("option", { value: "" }, "موقع جديد (اكتب الرابط)"));
    urlIn.closest(".url-row").hidden = siteSel.value !== "";
  };
  siteSel.addEventListener("change", () => { urlIn.closest(".url-row").hidden = siteSel.value !== ""; });
  clientSel.addEventListener("change", fillSites);
  const form = h("form", { class: "card", "data-state": "empty", novalidate: true },
    h("label", { for: "client" }, "العميل"), clientSel,
    h("label", { for: "site" }, "الموقع"), siteSel,
    h("div", { class: "url-row" }, h("label", { for: "url" }, "رابط الموقع"), urlIn,
      h("div", { class: "hint" }, "الصفحة الرئيسية للمتجر، مثل متجر سلة أو زد أو شوبيفاي."), urlErr),
    h("div", { class: "row", style: "margin-top:18px" }, submit, formErr));
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    urlErr.textContent = formErr.textContent = "";
    const body = siteSel.value ? { site_id: siteSel.value } : { client_id: clientSel.value, url: urlIn.value.trim() };
    if (!siteSel.value && !body.url) { urlErr.textContent = "اكتب رابط الموقع."; urlIn.focus(); return; }
    submit.disabled = true; submit.textContent = "جارٍ البدء…"; form.dataset.state = "loading";
    try {
      const r = await api("/v1/runs", { method: "POST", body, idempotent: true });
      form.dataset.state = "done";
      location.hash = `#/runs/${r.run_id}`;
    } catch (e) {
      form.dataset.state = "error";
      submit.disabled = false; submit.textContent = "ابدأ التشغيل";
      if (e.code === "invalid_url") { urlErr.textContent = URL_REASON[e.detail.reason] || "الرابط غير صالح."; urlIn.focus(); }
      else if (e.code === "run_already_active") {
        formErr.replaceChildren("يوجد تشغيل جارٍ لهذا الموقع. ",
          e.detail.run_id ? h("a", { href: `#/runs/${e.detail.run_id}` }, "افتحه") : "");
      } else formErr.textContent = e.title || "تعذّر بدء التشغيل.";
    }
  });
  const what = h("div", { class: "card" }, h("h2", { style: "margin-top:0" }, "ماذا سيحدث"),
    h("ol", { class: "steps" },
      h("li", {}, "نزحف على عيّنة من صفحات الموقع، ونحترم ملف robots.txt، ونتوقف عند أي حماية ضد الروبوتات ونكتب «لم نقِس» بدل تجاوزها."),
      h("li", {}, "نحلّل الصفحات ونعرض جزءًا منها في متصفح حقيقي لنرى ما يظهر بالجافاسكربت فقط."),
      h("li", {}, "تلصق إجابات ChatGPT وGemini وGoogle AI Overviews على أسئلة العميل، ونقيس ذكر البراند فيها."),
      h("li", {}, "قبل البناء ترى التكلفة القصوى للنموذج اللغوي، وسقفها لكل تشغيل."),
      h("li", {}, "التقارير لا تُسلَّم إلا بعد موافقة مراجِع باسمه، ولا يُطبَّق أي شيء على الموقع تلقائيًا.")));
  show(...head, form, what);
  fillSites();
}

// ================================================================== screen 5: run
const ACTIVE = ["queued", "measuring", "generating"];
export async function runScreen(runId) {
  const head = h("div", {}, h("h1", {}, "التشغيل"));
  if (!view().querySelector(`[data-run="${runId}"]`)) {
    show(head, h("div", { class: "card", "data-state": "loading", "aria-busy": "true" },
      h("div", { class: "sk" }), h("br"), h("div", { class: "sk" })));
  }
  const n = nav;
  let d;
  try { d = await api(`/v1/runs/${runId}`); } catch (e) {
    if (stale(n)) return;
    if (e.status === 404) return show(head, stateBox("error", "التشغيل غير موجود", "ربما حُذف أو لا يخص وكالتك.", h("a", { class: "btn", href: "#/clients" }, "العملاء")));
    return show(head, errorState(e, () => runScreen(runId)));
  }
  if (stale(n)) return;
  const run = d.run;
  const active = ACTIVE.includes(run.status);
  const notStarted = d.stages.every((s) => s.status === "pending");
  const failed = d.stages.find((s) => s.status === "failed");
  const state = run.status === "failed" ? "error" : (notStarted ? "empty" : (active ? "loading" : "done"));

  const header = h("div", { class: "row" },
    h("div", {}, h("h1", {}, run.client_name), h("div", { class: "sub" }, ltr(run.base_url), " · ",
      run.platform || "custom", " · بدأ ", fmtTime(run.created_at))),
    h("div", { class: "spacer" }), tag(RUN_STATUS[run.status] || [run.status, "muted"]),
    d.actions.can_cancel ? h("button", { class: "btn danger", onclick: () => act(`/v1/runs/${runId}/cancel`, runId) }, "إلغاء التشغيل") : null);

  const timeline = h("ol", { class: "timeline", "aria-label": "مراحل التشغيل" }, d.stages.map((s) => {
    const meta = [];
    if (s.status === "done" && s.finished_at) meta.push(`انتهت ${fmtTime(s.finished_at)}`);
    if (s.metrics?.skipped) meta.push(SKIP_REASON[s.metrics.skipped] || s.metrics.skipped);
    if (s.attempt > 1) meta.push(`المحاولة ${s.attempt}`);
    return h("li", { "data-stage": s.key, "data-status": s.status }, h("span", { class: "dot", "aria-hidden": "true" }),
      h("div", { style: "flex:1" }, h("div", { class: "row" }, h("span", { class: "stage-name" }, STAGE[s.key] || s.key),
        tag(STAGE_STATUS[s.status] || [s.status, "muted"])),
        meta.length ? h("div", { class: "stage-meta" }, meta.join(" · ")) : null,
        s.error ? h("div", { class: "field-error" }, `${s.error.code}: ${s.error.message || ""}`,
          s.error.retry_in_s ? ` · إعادة تلقائية بعد ${s.error.retry_in_s} ث` : "") : null,
        s.status === "failed" && run.status === "failed"
          ? h("button", { class: "btn", style: "margin-top:8px", onclick: () => act(`/v1/runs/${runId}/stages/${s.key}/retry`, runId) }, "أعد المحاولة")
          : null));
  }));

  const blocks = [header];
  if (state === "empty") blocks.push(stateBox("empty", "لم تبدأ المراحل", "التشغيل في الطابور وسيبدأ خلال لحظات.",
    d.actions.can_cancel ? h("button", { class: "btn danger", onclick: () => act(`/v1/runs/${runId}/cancel`, runId) }, "إلغاء") : null));
  if (state === "error") blocks.push(h("div", { class: "state error", role: "alert", "data-state": "error" },
    h("h2", {}, `فشلت مرحلة: ${STAGE[run.error?.stage] || run.error?.stage || "—"}`),
    h("p", { class: "sub" }, `${run.error?.code || ""}${run.error?.message ? " — " + run.error.message : ""}`)));
  blocks.push(h("section", { class: "card", "data-state": state }, h("h2", { style: "margin-top:0" }, "المراحل"), timeline));

  // evidence (screen 6 is v2: answers are pasted through the API)
  if (d.evidence.expected) blocks.push(h("section", { class: "card" }, h("h2", { style: "margin-top:0" }, "إجابات محركات الذكاء الاصطناعي"),
    h("p", {}, `لُصق ${d.evidence.captured} من ${d.evidence.expected} إجابة مطلوبة (`, d.evidence.engines.map((e) => ENGINES[e] || e).join("، "), ")."),
    h("div", { class: "hint" }, "شاشة لصق الإجابات تأتي في الإصدار التالي؛ حاليًا عبر واجهة البرمجة (POST /answers).")));

  if (d.actions.can_build) blocks.push(costPanel(runId, d));
  blocks.push(artefactsPanel(runId, d));
  show(h("div", { "data-run": runId, "data-run-status": run.status }, ...blocks));
  if (active) timer = setTimeout(() => { if (location.hash === `#/runs/${runId}`) runScreen(runId); }, 2500);
}

async function act(path, runId) {
  try { await api(path, { method: "POST", idempotent: true }); }
  catch (e) { alert(e.title || "تعذّر تنفيذ الطلب"); }
  runScreen(runId);
}

function costPanel(runId, d) {
  // Non-negotiable UI rule 4: the run's spend and the build ceiling are shown before Build.
  const est = d.cost_estimate;
  const kinds = [...new Set(est.steps.map((s) => s.kind))];
  const all = ["technical_audit", "ai_visibility", "content_brief"].filter(
    (k) => k === "technical_audit" || d.evidence.expected);
  const figures = h("div", { class: "cost", id: "cost" });
  const reason = h("div", { class: "field-error", role: "alert" });
  const build = h("button", { class: "btn", id: "build" }, "ابنِ التقارير");
  const boxes = all.map((k) => h("label", { style: "font-weight:400;display:flex;gap:8px;align-items:center" },
    h("input", { type: "checkbox", value: k, checked: kinds.includes(k) || k === "ai_visibility" }), KIND[k]));
  const render = (e) => {
    figures.replaceChildren(
      h("div", {}, h("span", {}, "أُنفق حتى الآن"), h("b", { "data-testid": "spent" }, usd(e.spent_usd))),
      h("div", {}, h("span", {}, "أقصى تكلفة لهذا البناء"), h("b", { "data-testid": "ceiling" }, usd(e.ceiling_usd))),
      h("div", {}, h("span", {}, "سقف التشغيل"), h("b", { "data-testid": "budget" }, usd(e.budget_usd))));
    build.disabled = !e.within_budget;
    reason.textContent = e.within_budget ? "" : "البناء سيتجاوز سقف التكلفة لهذا التشغيل؛ قلّل المخرجات المطلوبة.";
  };
  const selected = () => boxes.map((b) => b.querySelector("input")).filter((i) => i.checked).map((i) => i.value);
  boxes.forEach((b) => b.querySelector("input").addEventListener("change", async () => {
    const ks = selected();
    build.disabled = !ks.length;
    if (!ks.length) return;
    try { render(await api(`/v1/runs/${runId}/cost-estimate?kinds=${ks.join(",")}`)); }
    catch (e) { reason.textContent = e.title || "تعذّر حساب التكلفة"; build.disabled = true; }
  }));
  build.addEventListener("click", async () => {
    build.disabled = true; build.textContent = "جارٍ الإرسال…";
    try { await api(`/v1/runs/${runId}/build`, { method: "POST", body: { kinds: selected() }, idempotent: true }); runScreen(runId); }
    catch (e) { reason.textContent = e.title || "تعذّر البناء"; build.disabled = false; build.textContent = "ابنِ التقارير"; }
  });
  render(est);
  return h("section", { class: "card", "data-panel": "cost" }, h("h2", { style: "margin-top:0" }, "البناء والتكلفة"),
    h("p", { class: "hint" }, "التكلفة القصوى تفترض أطول ناتج مسموح للنموذج؛ الفعلية عادة أقل بكثير. النموذج يُرفض قبل الإرسال إذا تجاوز السقف."),
    figures, h("div", { class: "row" }, boxes), h("div", { class: "row", style: "margin-top:12px" }, build, reason));
}

function artefactsPanel(runId, d) {
  if (!d.artefacts.length) return h("section", { class: "card", "data-panel": "artefacts" }, h("h2", { style: "margin-top:0" }, "المخرجات"),
    h("p", { class: "hint" }, "لم تُبنَ مخرجات بعد."));
  const rows = d.artefacts.map((a) => {
    const v = a.latest_version;
    const st = !v ? ["لم يُبنَ بعد", "muted"] : (!v.build_ok ? ["فشل البناء", "bad"] : (VERSION_STATUS[v.status] || [v.status, "muted"]));
    return h("tr", { "data-artefact": a.kind }, h("td", {}, h("a", { href: `#/artefacts/${a.id}` }, KIND[a.kind] || a.kind)),
      h("td", {}, v ? `النسخة ${v.version}` : "—"), h("td", {}, tag(st)),
      h("td", {}, h("a", { class: "btn secondary", href: `#/artefacts/${a.id}` }, v && v.status === "pending_review" ? "راجِع ووافق" : "افتح")));
  });
  const deliver = h("button", { class: "btn", disabled: !d.actions.can_deliver }, "سلّم للعميل (رابط)");
  const out = h("div", { class: "hint" });
  deliver.addEventListener("click", async () => {
    deliver.disabled = true;
    try {
      const r = await api(`/v1/runs/${runId}/deliver`, { method: "POST", body: { channel: "link" }, idempotent: true });
      out.replaceChildren("روابط التسليم (صالحة لدقائق): ", ...(r.links || []).map((l) => h("div", {}, h("a", { href: l.url, target: "_blank", rel: "noopener" }, KIND[l.kind] || l.kind))));
    } catch (e) { out.textContent = e.title || "تعذّر التسليم"; deliver.disabled = false; }
  });
  return h("section", { class: "card", "data-panel": "artefacts" }, h("h2", { style: "margin-top:0" }, "المخرجات وبوابة الموافقة"),
    h("table", {}, h("tr", {}, ["المخرج", "النسخة", "الحالة", ""].map((t) => h("th", {}, t))), rows),
    h("div", { class: "row", style: "margin-top:12px" }, deliver,
      d.actions.can_deliver ? null : h("span", { class: "hint" }, "التسليم متاح فقط بعد موافقة مراجِع على كل المخرجات.")), out);
}

// ================================================================== screens 7 + 8: reader & approval gate
export async function artefactScreen(artefactId, versionNo) {
  show(h("div", { "data-state": "loading", "aria-busy": "true", class: "card" }, h("div", { class: "sk" }), h("br"), h("div", { class: "sk" })));
  const n = nav;
  let vs;
  try { vs = await api(`/v1/artefacts/${artefactId}/versions`); } catch (e) {
    if (stale(n)) return;
    if (e.status === 404 || e.status === 400) return show(stateBox("error", "هذا المخرج غير موجود",
      "الرابط غير صحيح أو المخرج لا يخص وكالتك (404).", h("a", { class: "btn", href: "#/clients" }, "العملاء")));
    return show(errorState(e, () => artefactScreen(artefactId, versionNo)));
  }
  if (stale(n)) return;
  const back = h("a", { href: `#/runs/${vs.artefact.run_id}` }, "← العودة إلى التشغيل");
  const title = h("h1", {}, KIND[vs.artefact.kind] || vs.artefact.kind);
  if (!vs.items.length) return show(back, title, stateBox("empty", "لم يُبنَ بعد", "سيظهر هنا بعد أن يكتمل بناء التقارير لهذا التشغيل.",
    h("a", { class: "btn", href: `#/runs/${vs.artefact.run_id}` }, "شاشة التشغيل")));
  const latest = vs.items[0];
  const v = versionNo ? vs.items.find((x) => x.version === Number(versionNo)) : latest;
  if (!v) return show(back, title, stateBox("error", "هذه النسخة غير موجودة (404)", "", h("a", { class: "btn", href: `#/artefacts/${artefactId}` }, "أحدث نسخة")));
  const isLatest = v.id === latest.id;

  const statusbar = h("div", { class: "statusbar", "data-testid": "statusbar" },
    tag(!v.build_ok ? ["فشل البناء", "bad"] : (VERSION_STATUS[v.status] || [v.status, "muted"])),
    h("span", {}, `النسخة ${v.version} · بُنيت ${fmtTime(v.created_at)}`),
    isLatest ? null : h("a", { href: `#/artefacts/${artefactId}` }, "نسخة أحدث متاحة"),
    tag(["كل رقم مقاس ومربوط بمصدره", "info"]));

  let docArea;
  if (!v.build_ok) {
    docArea = stateBox("error", "المخرج لم يُبنَ", `فشل البناء: ${v.build_error || ""}. لا يُعرض نص فيه رقم بلا مصدر.`);
  } else {
    docArea = h("div", { "data-state": "loading", class: "card" }, h("div", { class: "sk" }));
    loadDoc(artefactId, v, docArea);
  }
  show(h("div", { "data-artefact-view": vs.artefact.kind }, back, title, statusbar,
    h("div", { class: "reader" }, h("div", {}, docArea, numbersPanel(artefactId, v)), gate(vs, v, isLatest))));
}

async function loadDoc(artefactId, v, slot) {
  try {
    const resp = await api(`/v1/artefacts/${artefactId}/versions/${v.version}/body`, { raw: true });
    const html = await resp.text();
    // The report quotes crawled text: shown in a sandbox with no scripts, forms or navigation.
    const frame = h("iframe", { class: "doc", sandbox: "", title: "نص المخرج", "data-state": "done" });
    frame.srcdoc = html;
    slot.replaceWith(frame);
  } catch (e) {
    slot.replaceWith(e.status === 404 ? stateBox("error", "النص غير موجود (404)", "ملف المخرج غير موجود في التخزين.")
      : (e.code === "evidence_missing" ? stateBox("error", "ملف المخرج غير متاح", "أعد البناء من شاشة التشغيل.")
        : errorState(e, () => loadDoc(artefactId, v, slot))));
  }
}

function numbersPanel(artefactId, v) {
  const box = h("details", { class: "card" }, h("summary", {}, "مصدر كل رقم في هذه النسخة"));
  box.addEventListener("toggle", async () => {
    if (!box.open || box.dataset.loaded) return;
    box.dataset.loaded = "1";
    try {
      const r = await api(`/v1/artefacts/${artefactId}/versions/${v.version}/numbers`);
      box.append(h("table", {}, h("tr", {}, ["المفتاح", "القيمة", "المصدر", "طريقة القياس"].map((t) => h("th", {}, t))),
        r.items.map((n) => h("tr", {}, h("td", { class: "mono", dir: "ltr" }, n.key),
          h("td", {}, n.value_num != null ? ltr(`${n.value_num}${n.unit ? " " + n.unit : ""}`) : (n.value_text === "not_measured" ? "لم نقِس" : n.value_text)),
          h("td", { class: "mono", dir: "ltr" }, n.source_table), h("td", { class: "mono", dir: "ltr" }, n.method)))));
    } catch (e) { box.append(h("div", { class: "field-error" }, e.title || "تعذّر التحميل")); }
  });
  return box;
}

// ------------------------------------------------------------------ screen 8: the approval gate
function gate(vs, v, isLatest) {
  const box = h("aside", { class: "card gate", "data-panel": "gate" }, h("h2", { style: "margin-top:0" }, "بوابة الموافقة"));
  const decided = v.approvals[0];
  if (decided) {
    const st = VERSION_STATUS[{ approve: "approved", reject: "rejected", request_changes: "changes_requested" }[decided.decision]];
    box.append(h("div", { class: decided.decision === "approve" ? "badge-approved" : "notice", "data-state": "done", "data-testid": "decision" },
      `${st[0]} — ${decided.reviewer_name} — ${fmtTime(decided.decided_at)}`),
      decided.note ? h("p", { class: "hint" }, decided.note) : null);
    if (decided.decision === "approve") return box;
  }
  if (!v.build_ok) { box.append(h("div", { class: "field-error", role: "alert" }, "المخرج لم يُبنَ، فلا يمكن الموافقة عليه.")); return box; }
  if (!isLatest) { box.append(h("p", { class: "hint" }, "هذه نسخة قديمة. الموافقة تكون على أحدث نسخة فقط.")); return box; }
  if (me && !me.is_reviewer) { box.append(h("p", { class: "hint" }, "حسابك ليس مراجِعًا، فلا يمكنك اتخاذ قرار.")); return box; }

  const name = h("input", { type: "text", id: "reviewer-name", autocomplete: "off" });
  const note = h("textarea", { id: "note", rows: "3" });
  const err = h("div", { class: "field-error", role: "alert", "data-testid": "gate-error" });
  const btns = {
    approve: h("button", { class: "btn", "data-decision": "approve" }, "أوافق على هذه النسخة"),
    request_changes: h("button", { class: "btn secondary", "data-decision": "request_changes" }, "اطلب تعديلات"),
    reject: h("button", { class: "btn danger", "data-decision": "reject" }, "ارفض"),
  };
  // Non-negotiable UI rule 1: no decision without a typed reviewer name (no checkbox).
  const sync = () => Object.values(btns).forEach((b) => { b.disabled = !name.value.trim(); });
  name.addEventListener("input", () => { err.textContent = ""; sync(); });
  sync();
  for (const [decision, btn] of Object.entries(btns)) {
    btn.addEventListener("click", async () => {
      if (!name.value.trim()) { err.textContent = "الاسم مطلوب"; return; }
      Object.values(btns).forEach((b) => { b.disabled = true; });
      btn.textContent = "جارٍ الإرسال…";
      box.dataset.state = "loading";
      try {
        await api("/v1/approvals", { method: "POST", idempotent: true, body: {
          artefact_version_id: v.id, decision, reviewer_name: name.value.trim(), note: note.value.trim() || null } });
        artefactScreen(vs.artefact.id);
      } catch (e) {
        box.dataset.state = "error";
        err.textContent = e.code === "approval_requires_reviewer" ? "الاسم مطلوب، وحسابك يجب أن يكون مراجِعًا."
          : e.code === "artefact_not_ready" ? "المخرج لم يُبنَ أو توجد نسخة أحدث."
          : (e.title || "تعذّر تسجيل القرار");
        btn.textContent = { approve: "أوافق على هذه النسخة", request_changes: "اطلب تعديلات", reject: "ارفض" }[decision];
        sync();
      }
    });
  }
  box.append(h("p", { class: "hint" }, "قرارك مربوط بهذه النسخة بالذات؛ أي نسخة جديدة تعود لانتظار المراجعة. لا يُطبَّق شيء على الموقع تلقائيًا."),
    h("label", { for: "reviewer-name" }, "اسمك كما سيظهر في سجل الموافقات"), name,
    h("label", { for: "note" }, "ملاحظة (اختياري)"), note,
    h("div", { class: "row", style: "margin-top:14px" }, btns.approve, btns.request_changes, btns.reject), err);
  return box;
}
