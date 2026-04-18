// App.jsx — TET Business Operating System (Bilingual AR/EN)
import { useState, useEffect, useCallback } from "react"
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer,
  LineChart, Line,
} from "recharts"
import storage from "./storage"
import translations from "./i18n/translations"

// ─── COLORS ──────────────────────────────────────────────────
const C = {
  primary: "#0D4F63", accent: "#E8A045", success: "#2D9B6F",
  danger: "#D94F4F", bg: "#F5F3EE", card: "#FFFFFF",
  text: "#1C1C2E", muted: "#8A8A9A", border: "#E8E6E0",
  purple: "#7B5EA7", orange: "#E8761A",
}

// ─── HELPERS ─────────────────────────────────────────────────
const uid  = () => Math.random().toString(36).slice(2, 10)
const now  = () => new Date().toISOString().split("T")[0]
const fmt  = (n, lang) => lang === "ar"
  ? `${(+n || 0).toLocaleString("ar-EG")} ج`
  : `EGP ${(+n || 0).toLocaleString("en-US")}`

// ─── ROLE CONFIG ──────────────────────────────────────────────
const getRoles = (T) => ({
  admin:     { label: T.roleAdmin,     pin: "1234", color: C.primary, icon: "◈", tabs: ["dashboard","leads","followups","bookings","expenses","reports"] },
  telesales: { label: T.roleTeleSales, pin: "0000", color: C.success, icon: "◎", tabs: ["leads","followups","bookings"] },
  finance:   { label: T.roleFinance,   pin: "5678", color: C.accent,  icon: "↑", tabs: ["dashboard","bookings","expenses","reports"] },
})

const getLeadStages = (T) => [
  { id: "new",        label: T.stageNew,       color: C.muted,   bg: "#F0F0F0" },
  { id: "contacted",  label: T.stageContacted,  color: C.primary, bg: "#E8F4F8" },
  { id: "interested", label: T.stageInterested, color: C.purple,  bg: "#F0EBF8" },
  { id: "offered",    label: T.stageOffered,    color: C.accent,  bg: "#FDF3E3" },
  { id: "enrolled",   label: T.stageEnrolled,   color: C.success, bg: "#E8F5EF" },
  { id: "lost",       label: T.stageLost,       color: C.danger,  bg: "#FDEAEA" },
]

const getCourses = () => [
  "American English Pronunciation",
  "English Shortcuts",
  "Everyday Conversations – Private",
  "Everyday Conversations – Group",
  "Learn English Without Learning English",
  "Other / أخرى",
]

const getSources     = (T) => [T.srcFacebook, T.srcInstagram, T.srcTikTok, T.srcWhatsApp, T.srcReferral, T.srcYouTube, T.srcOther]
const getChannels    = (T) => [T.channelWhatsApp, T.channelCall, T.channelInstaDM, T.channelFbDM, T.channelTikTok, T.channelOther]
const getOutcomes    = (T) => [T.outcomeInterested, T.outcomeNotInterested, T.outcomeNoAnswer, T.outcomeEnrolled, T.outcomePostponed, T.outcomeLost]
const getPayments    = (T) => [T.payVodafone, T.payInstaPay, T.payBank, T.payCash, T.payOnline]
const getExpenseCats = (T) => [T.catMarketing, T.catSalaries, T.catPlatforms, T.catContent, T.catAdmin, T.catOther]

const getAllTabs = (T) => [
  { id: "dashboard",  label: T.tabDashboard,  icon: "◈" },
  { id: "leads",      label: T.tabLeads,       icon: "◎" },
  { id: "followups",  label: T.tabFollowups,   icon: "↻" },
  { id: "bookings",   label: T.tabBookings,    icon: "✓" },
  { id: "expenses",   label: T.tabExpenses,    icon: "↓" },
  { id: "reports",    label: T.tabReports,     icon: "≡" },
]

// ─── SHARED UI ────────────────────────────────────────────────
const inputStyle = (dir="rtl") => ({
  width: "100%", padding: "10px 12px", borderRadius: 10,
  border: `1.5px solid ${C.border}`, fontSize: 14, color: C.text,
  background: C.bg, outline: "none", fontFamily: "inherit",
  boxSizing: "border-box", direction: dir,
})

const btnStyle = (bg = C.primary, full = true) => ({
  background: bg, color: "#fff", border: "none", borderRadius: 10,
  padding: "11px 20px", fontSize: 13, fontWeight: 700, cursor: "pointer",
  width: full ? "100%" : "auto", fontFamily: "inherit", marginTop: full ? 8 : 0,
})

function Field({ label, children, half }) {
  return (
    <div style={{ marginBottom: 14, width: half ? "48%" : "100%" }}>
      <label style={{ display: "block", fontSize: 11, fontWeight: 700, color: C.muted, marginBottom: 5, textTransform: "uppercase", letterSpacing: 0.5 }}>{label}</label>
      {children}
    </div>
  )
}

function Modal({ title, onClose, children, wide }) {
  return (
    <div style={{ position: "fixed", inset: 0, background: "rgba(13,79,99,0.4)", backdropFilter: "blur(4px)", zIndex: 1000, display: "flex", alignItems: "center", justifyContent: "center", padding: 16 }} onClick={onClose}>
      <div style={{ background: C.card, borderRadius: 20, padding: "26px 30px", width: "100%", maxWidth: wide ? 680 : 480, maxHeight: "90vh", overflowY: "auto", boxShadow: "0 24px 60px rgba(0,0,0,0.18)" }} onClick={e => e.stopPropagation()}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 22 }}>
          <h3 style={{ margin: 0, fontSize: 17, fontWeight: 800, color: C.primary }}>{title}</h3>
          <button onClick={onClose} style={{ background: "none", border: "none", fontSize: 20, cursor: "pointer", color: C.muted }}>✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}

function KPI({ label, value, sub, color, icon }) {
  return (
    <div style={{ background: C.card, borderRadius: 14, padding: "18px 20px", boxShadow: "0 2px 10px rgba(0,0,0,0.05)", borderTop: `4px solid ${color}`, display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={{ fontSize: 20, color }}>{icon}</div>
      <div style={{ fontSize: 22, fontWeight: 900, color: C.text, letterSpacing: -0.5 }}>{value}</div>
      <div style={{ fontSize: 12, color: C.muted }}>{label}</div>
      {sub && <div style={{ fontSize: 11, color: C.muted, marginTop: -3 }}>{sub}</div>}
    </div>
  )
}

function Tag({ label, color, bg }) {
  return <span style={{ background: bg || "#eee", color: color || C.muted, borderRadius: 20, padding: "3px 10px", fontSize: 11, fontWeight: 700, whiteSpace: "nowrap" }}>{label}</span>
}

// ─── LOGIN ────────────────────────────────────────────────────
function Login({ onLogin, lang, setLang, T }) {
  const [selected, setSelected] = useState(null)
  const [pin, setPin]           = useState("")
  const [err, setErr]           = useState("")
  const ROLES = getRoles(T)

  const tryLogin = () => {
    if (ROLES[selected].pin === pin) { onLogin(selected) }
    else { setErr(T.pinWrong); setPin("") }
  }

  return (
    <div style={{ minHeight: "100vh", background: `linear-gradient(135deg, ${C.primary} 0%, #1a6b84 100%)`, display: "flex", alignItems: "center", justifyContent: "center" }}>
      <div style={{ background: C.card, borderRadius: 24, padding: "40px 36px", width: 360, boxShadow: "0 32px 80px rgba(0,0,0,0.25)" }}>
        {/* Lang toggle */}
        <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 20 }}>
          <button onClick={() => setLang(lang === "ar" ? "en" : "ar")} style={{ background: C.bg, border: `1.5px solid ${C.border}`, borderRadius: 20, padding: "5px 14px", fontSize: 12, fontWeight: 800, cursor: "pointer", color: C.primary, fontFamily: "inherit" }}>
            {lang === "ar" ? "EN" : "عربي"}
          </button>
        </div>

        <div style={{ textAlign: "center", marginBottom: 32 }}>
          <div style={{ fontSize: 36, marginBottom: 8 }}>🎓</div>
          <h2 style={{ margin: 0, fontSize: 22, fontWeight: 900, color: C.primary }}>{T.appName}</h2>
          <p style={{ margin: "6px 0 0", color: C.muted, fontSize: 13 }}>{T.appSubtitle}</p>
        </div>

        {!selected ? (
          <>
            <p style={{ textAlign: "center", color: C.muted, fontSize: 13, marginBottom: 20 }}>{T.chooseRole}</p>
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {Object.entries(ROLES).map(([key, r]) => (
                <button key={key} onClick={() => setSelected(key)} style={{ background: r.color, color: "#fff", border: "none", borderRadius: 12, padding: "14px 20px", fontSize: 15, fontWeight: 700, cursor: "pointer", fontFamily: "inherit", display: "flex", alignItems: "center", gap: 10 }}>
                  <span>{r.icon}</span> {r.label}
                </button>
              ))}
            </div>
          </>
        ) : (
          <>
            <p style={{ textAlign: "center", color: C.muted, fontSize: 13, marginBottom: 16 }}>
              {T.pinFor} <strong style={{ color: ROLES[selected].color }}>{ROLES[selected].label}</strong>
            </p>
            <input
              type="password" value={pin}
              onChange={e => { setPin(e.target.value); setErr("") }}
              onKeyDown={e => e.key === "Enter" && tryLogin()}
              placeholder={T.enterPin}
              style={{ ...inputStyle("ltr"), textAlign: "center", fontSize: 20, letterSpacing: 8 }}
              maxLength={6}
            />
            {err && <p style={{ color: C.danger, fontSize: 12, textAlign: "center", marginTop: 8 }}>{err}</p>}
            <button onClick={tryLogin} style={{ ...btnStyle(), marginTop: 14 }}>{T.login}</button>
            <button onClick={() => { setSelected(null); setPin(""); setErr("") }} style={{ ...btnStyle("#aaa"), marginTop: 8 }}>{T.back}</button>
          </>
        )}
      </div>
    </div>
  )
}

// ─── DASHBOARD ────────────────────────────────────────────────
function Dashboard({ leads, bookings, expenses, followups, role, lang, T }) {
  const m = new Date().getMonth(), y = new Date().getFullYear()
  const inMonth = (arr, d = "date") => arr.filter(x => { const dt = new Date(x[d]); return dt.getMonth() === m && dt.getFullYear() === y })
  const mBookings = inMonth(bookings)
  const mLeads    = inMonth(leads, "createdAt")
  const mExp      = inMonth(expenses)
  const mRev      = mBookings.reduce((s, b) => s + (+b.amount || 0), 0)
  const mExpTotal = mExp.reduce((s, e) => s + (+e.amount || 0), 0)
  const enrolled  = leads.filter(l => l.status === "enrolled").length
  const conv      = mLeads.length ? ((mLeads.filter(l => l.status === "enrolled").length / mLeads.length) * 100).toFixed(0) : 0
  const todayFups = followups.filter(f => f.date === now()).length
  const overdueFups = leads.filter(l => l.nextFollowup && l.nextFollowup <= now() && l.status !== "enrolled" && l.status !== "lost")
  const STAGES = getLeadStages(T)
  const stageOf = (id) => STAGES.find(s => s.id === id) || STAGES[0]

  const chartData = Array.from({ length: 6 }, (_, i) => {
    const d = new Date(); d.setMonth(d.getMonth() - (5 - i))
    const mm = d.getMonth(), yy = d.getFullYear()
    const rev = bookings.filter(b => { const bd = new Date(b.date); return bd.getMonth() === mm && bd.getFullYear() === yy }).reduce((s, b) => s + (+b.amount || 0), 0)
    const exp = expenses.filter(e => { const ed = new Date(e.date); return ed.getMonth() === mm && ed.getFullYear() === yy }).reduce((s, e) => s + (+e.amount || 0), 0)
    return { name: T.months[mm], revenue: rev, expenses: exp }
  })

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 14 }}>
        {role !== "telesales" && <KPI label={T.monthRevenue} value={fmt(mRev, lang)} color={C.success} icon="↑" sub={`${mBookings.length} ${T.studentsCount}`} />}
        {role !== "telesales" && <KPI label={T.netProfit} value={fmt(mRev - mExpTotal, lang)} color={mRev - mExpTotal >= 0 ? C.success : C.danger} icon="◈" />}
        <KPI label={T.monthLeads} value={mLeads.length} color={C.primary} icon="◎" sub={`${conv}% ${T.conversionRate}`} />
        <KPI label={T.enrolledStudents} value={enrolled} color={C.success} icon="✓" />
        <KPI label={T.todayFollowups} value={todayFups} color={C.accent} icon="↻" />
        {overdueFups.length > 0 && <KPI label={T.overdueFollowups} value={overdueFups.length} color={C.danger} icon="!" sub={T.overdueSubtitle} />}
      </div>

      <div style={{ display: "grid", gridTemplateColumns: role === "telesales" ? "1fr" : "2fr 1fr", gap: 18 }}>
        {role !== "telesales" && (
          <div style={{ background: C.card, borderRadius: 14, padding: 22, boxShadow: "0 2px 10px rgba(0,0,0,0.05)" }}>
            <h4 style={{ margin: "0 0 18px", color: C.primary, fontSize: 13, fontWeight: 800 }}>{T.revenueVsExpenses}</h4>
            <ResponsiveContainer width="100%" height={180}>
              <BarChart data={chartData} barGap={3}>
                <XAxis dataKey="name" tick={{ fontSize: 10, fill: C.muted }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 9, fill: C.muted }} axisLine={false} tickLine={false} tickFormatter={v => `${(v / 1000).toFixed(0)}k`} />
                <Tooltip formatter={v => fmt(v, lang)} contentStyle={{ borderRadius: 10, border: "none", fontSize: 11 }} />
                <Bar dataKey="revenue" fill={C.success} radius={[5, 5, 0, 0]} name={T.revenueLabel} />
                <Bar dataKey="expenses" fill={C.danger} radius={[5, 5, 0, 0]} name={T.expensesLabel} opacity={0.7} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
        <div style={{ background: C.card, borderRadius: 14, padding: 22, boxShadow: "0 2px 10px rgba(0,0,0,0.05)" }}>
          <h4 style={{ margin: "0 0 14px", color: C.primary, fontSize: 13, fontWeight: 800 }}>{T.leadsByStage}</h4>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {STAGES.map(s => {
              const count = leads.filter(l => l.status === s.id).length
              const pct = leads.length ? (count / leads.length * 100).toFixed(0) : 0
              return (
                <div key={s.id} style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <div style={{ fontSize: 11, color: s.color, fontWeight: 700, width: 90, flexShrink: 0 }}>{s.label}</div>
                  <div style={{ flex: 1, height: 8, background: C.bg, borderRadius: 4, overflow: "hidden" }}>
                    <div style={{ height: "100%", width: `${pct}%`, background: s.color, borderRadius: 4, minWidth: count ? 4 : 0 }} />
                  </div>
                  <div style={{ fontSize: 12, color: C.muted, width: 24, textAlign: "left" }}>{count}</div>
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {overdueFups.length > 0 && (
        <div style={{ background: "#FFF3CD", borderRadius: 14, padding: 20, border: `1.5px solid ${C.accent}` }}>
          <h4 style={{ margin: "0 0 12px", color: C.orange, fontSize: 13, fontWeight: 800 }}>{T.urgentFollowups}</h4>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {overdueFups.slice(0, 5).map(l => (
              <div key={l.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", background: C.card, borderRadius: 10, padding: "10px 14px" }}>
                <div>
                  <span style={{ fontWeight: 700, fontSize: 13 }}>{l.name}</span>
                  <span style={{ color: C.muted, fontSize: 11, margin: "0 8px" }}>{l.phone}</span>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <Tag label={stageOf(l.status).label} color={stageOf(l.status).color} bg={stageOf(l.status).bg} />
                  <span style={{ color: C.danger, fontSize: 11, fontWeight: 700 }}>{T.since} {l.nextFollowup}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

// ─── LEADS ────────────────────────────────────────────────────
function LeadsTab({ leads, setLeads, followups, setFollowups, save, role, lang, T }) {
  const STAGES   = getLeadStages(T)
  const COURSES  = getCourses()
  const SOURCES  = getSources(T)
  const CHANNELS = getChannels(T)
  const OUTCOMES = getOutcomes(T)
  const stageOf  = (id) => STAGES.find(s => s.id === id) || STAGES[0]

  const [modal,      setModal]      = useState(false)
  const [fupModal,   setFupModal]   = useState(null)
  const [viewModal,  setViewModal]  = useState(null)
  const [stageFilter,setStageFilter]= useState("all")
  const [search,     setSearch]     = useState("")
  const emptyForm = { name: "", phone: "", source: SOURCES[0], course: COURSES[0], notes: "", createdAt: now(), nextFollowup: "", assignedTo: "", status: "new" }
  const emptyFup  = { date: now(), channel: CHANNELS[0], outcome: OUTCOMES[0], notes: "", nextFollowup: "" }
  const [form,    setForm]    = useState(emptyForm)
  const [fupForm, setFupForm] = useState(emptyFup)

  const addLead = () => {
    if (!form.name || !form.phone) return alert(lang === "ar" ? "الاسم والتليفون مطلوبين" : "Name and phone are required")
    const next = [{ id: uid(), ...form }, ...leads]
    setLeads(next); save("leads", next); setModal(false); setForm(emptyForm)
  }

  const updateStatus = (id, status) => {
    const next = leads.map(l => l.id === id ? { ...l, status } : l)
    setLeads(next); save("leads", next)
  }

  const addFollowup = () => {
    if (!fupForm.notes) return alert(lang === "ar" ? "أضف ملاحظات المتابعة" : "Please add follow-up notes")
    const fup  = { id: uid(), leadId: fupModal.id, by: role, ...fupForm }
    const fups = [fup, ...followups]
    setFollowups(fups); save("followups", fups)
    const next = leads.map(l => {
      if (l.id !== fupModal.id) return l
      let st = l.status
      if (fupForm.outcome === OUTCOMES[3]) st = "enrolled"
      else if (fupForm.outcome === OUTCOMES[5]) st = "lost"
      else if (fupForm.outcome === OUTCOMES[0]) st = "interested"
      else if (fupForm.outcome === OUTCOMES[1]) st = "contacted"
      else if (st === "new") st = "contacted"
      return { ...l, status: st, nextFollowup: fupForm.nextFollowup || l.nextFollowup }
    })
    setLeads(next); save("leads", next)
    setFupModal(null); setFupForm(emptyFup)
  }

  const delLead = (id) => {
    if (!confirm(T.confirmDeleteLead)) return
    const next = leads.filter(l => l.id !== id)
    setLeads(next); save("leads", next)
  }

  const leadFups = (id) => followups.filter(f => f.leadId === id).sort((a, b) => new Date(b.date) - new Date(a.date))

  const filtered = [...leads]
    .filter(l => stageFilter === "all" || l.status === stageFilter)
    .filter(l => l.name?.toLowerCase().includes(search.toLowerCase()) || l.phone?.includes(search))
    .sort((a, b) => new Date(b.createdAt) - new Date(a.createdAt))

  return (
    <div>
      <div style={{ display: "flex", gap: 10, marginBottom: 16, flexWrap: "wrap", alignItems: "center" }}>
        <input value={search} onChange={e => setSearch(e.target.value)} placeholder={`🔍  ${T.search}`} style={{ ...inputStyle(), flex: 1, minWidth: 180 }} />
        <select value={stageFilter} onChange={e => setStageFilter(e.target.value)} style={{ ...inputStyle(), width: "auto" }}>
          <option value="all">{T.allStages} ({leads.length})</option>
          {STAGES.map(s => <option key={s.id} value={s.id}>{s.label} ({leads.filter(l => l.status === s.id).length})</option>)}
        </select>
        <button onClick={() => setModal(true)} style={btnStyle(C.primary, false)}>{T.newLead}</button>
      </div>

      <div style={{ display: "flex", gap: 8, marginBottom: 16, flexWrap: "wrap" }}>
        {STAGES.map(s => (
          <button key={s.id} onClick={() => setStageFilter(s.id === stageFilter ? "all" : s.id)} style={{
            background: stageFilter === s.id ? s.color : s.bg,
            color: stageFilter === s.id ? "#fff" : s.color,
            border: `1.5px solid ${s.color}`, borderRadius: 20,
            padding: "5px 14px", fontSize: 12, fontWeight: 700, cursor: "pointer", fontFamily: "inherit",
          }}>
            {s.label} · {leads.filter(l => l.status === s.id).length}
          </button>
        ))}
      </div>

      <div style={{ background: C.card, borderRadius: 14, overflow: "hidden", boxShadow: "0 2px 10px rgba(0,0,0,0.05)" }}>
        {filtered.length === 0
          ? <div style={{ textAlign: "center", padding: 60, color: C.muted }}>{T.noLeads}</div>
          : (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead style={{ background: C.bg }}>
                <tr style={{ color: C.muted, fontWeight: 700, fontSize: 11 }}>
                  {[T.fullName, T.phone, T.source, T.course, T.currentStage, T.nextFollowupDate, ""].map((h, i) => (
                    <th key={i} style={{ padding: "13px 14px", textAlign: lang === "ar" ? "right" : "left" }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {filtered.map(l => {
                  const stage   = stageOf(l.status)
                  const fups    = leadFups(l.id)
                  const overdue = l.nextFollowup && l.nextFollowup <= now() && l.status !== "enrolled" && l.status !== "lost"
                  return (
                    <tr key={l.id} style={{ borderTop: `1px solid ${C.border}`, background: overdue ? "#FFF8ED" : "white" }}>
                      <td style={{ padding: "12px 14px" }}>
                        <div style={{ fontWeight: 700 }}>{l.name}</div>
                        {fups.length > 0 && <div style={{ fontSize: 10, color: C.muted }}>{fups.length} {T.followupCount}</div>}
                      </td>
                      <td style={{ padding: "12px 14px", color: C.muted, fontFamily: "monospace" }}>{l.phone}</td>
                      <td style={{ padding: "12px 14px" }}><Tag label={l.source} color={C.primary} bg="#E8F4F8" /></td>
                      <td style={{ padding: "12px 14px", color: C.muted, maxWidth: 130, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{l.course}</td>
                      <td style={{ padding: "12px 14px" }}>
                        <select value={l.status} onChange={e => updateStatus(l.id, e.target.value)} style={{ background: stage.bg, color: stage.color, border: `1.5px solid ${stage.color}`, borderRadius: 20, padding: "3px 10px", fontSize: 11, fontWeight: 700, cursor: "pointer", fontFamily: "inherit" }}>
                          {STAGES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
                        </select>
                      </td>
                      <td style={{ padding: "12px 14px" }}>
                        {l.nextFollowup
                          ? <span style={{ color: overdue ? C.danger : C.muted, fontSize: 12, fontWeight: overdue ? 700 : 400 }}>{overdue ? "⚠ " : ""}{l.nextFollowup}</span>
                          : <span style={{ color: C.muted, fontSize: 11 }}>—</span>}
                      </td>
                      <td style={{ padding: "12px 14px" }}>
                        <div style={{ display: "flex", gap: 6 }}>
                          <button onClick={() => setFupModal(l)} style={{ background: C.success + "20", color: C.success, border: "none", borderRadius: 8, padding: "5px 10px", fontSize: 12, fontWeight: 700, cursor: "pointer" }}>{T.addFollowup}</button>
                          <button onClick={() => setViewModal(l)} style={{ background: C.primary + "15", color: C.primary, border: "none", borderRadius: 8, padding: "5px 10px", fontSize: 12, cursor: "pointer" }}>👁</button>
                          {role === "admin" && <button onClick={() => delLead(l.id)} style={{ background: "none", border: "none", color: C.danger, cursor: "pointer", fontSize: 15 }}>🗑</button>}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
      </div>

      {/* Add Lead Modal */}
      {modal && (
        <Modal title={T.newLead} onClose={() => setModal(false)}>
          <Field label={T.fullName}><input value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} style={inputStyle()} placeholder={T.fullName} /></Field>
          <Field label={T.phone}><input value={form.phone} onChange={e => setForm({ ...form, phone: e.target.value })} style={inputStyle()} placeholder="01xxxxxxxxx" /></Field>
          <div style={{ display: "flex", gap: "4%", flexWrap: "wrap" }}>
            <Field label={T.source} half><select value={form.source} onChange={e => setForm({ ...form, source: e.target.value })} style={inputStyle()}>{SOURCES.map(s => <option key={s}>{s}</option>)}</select></Field>
            <Field label={T.interestedCourse} half><select value={form.course} onChange={e => setForm({ ...form, course: e.target.value })} style={inputStyle()}>{COURSES.map(c => <option key={c}>{c}</option>)}</select></Field>
          </div>
          <div style={{ display: "flex", gap: "4%", flexWrap: "wrap" }}>
            <Field label={T.currentStage} half><select value={form.status} onChange={e => setForm({ ...form, status: e.target.value })} style={inputStyle()}>{STAGES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}</select></Field>
            <Field label={T.nextFollowupDate} half><input type="date" value={form.nextFollowup} onChange={e => setForm({ ...form, nextFollowup: e.target.value })} style={inputStyle()} /></Field>
          </div>
          <Field label={T.responsible}><input value={form.assignedTo} onChange={e => setForm({ ...form, assignedTo: e.target.value })} style={inputStyle()} /></Field>
          <Field label={T.notes}><textarea value={form.notes} onChange={e => setForm({ ...form, notes: e.target.value })} style={{ ...inputStyle(), minHeight: 70, resize: "vertical" }} /></Field>
          <button onClick={addLead} style={btnStyle()}>{T.saveLead}</button>
        </Modal>
      )}

      {/* Follow-up Modal */}
      {fupModal && (
        <Modal title={`${T.followupFor} — ${fupModal.name}`} onClose={() => setFupModal(null)}>
          <div style={{ background: C.bg, borderRadius: 10, padding: "10px 14px", marginBottom: 16, fontSize: 12, color: C.muted }}>
            📞 {fupModal.phone} · {fupModal.course}
          </div>
          <Field label={T.followupDate}><input type="date" value={fupForm.date} onChange={e => setFupForm({ ...fupForm, date: e.target.value })} style={inputStyle()} /></Field>
          <div style={{ display: "flex", gap: "4%", flexWrap: "wrap" }}>
            <Field label={T.contactChannel} half><select value={fupForm.channel} onChange={e => setFupForm({ ...fupForm, channel: e.target.value })} style={inputStyle()}>{CHANNELS.map(c => <option key={c}>{c}</option>)}</select></Field>
            <Field label={T.outcome} half><select value={fupForm.outcome} onChange={e => setFupForm({ ...fupForm, outcome: e.target.value })} style={inputStyle()}>{OUTCOMES.map(o => <option key={o}>{o}</option>)}</select></Field>
          </div>
          <Field label={T.callNotes}><textarea value={fupForm.notes} onChange={e => setFupForm({ ...fupForm, notes: e.target.value })} style={{ ...inputStyle(), minHeight: 80, resize: "vertical" }} placeholder={T.callNotesPlaceholder} /></Field>
          <Field label={T.nextFollowup}><input type="date" value={fupForm.nextFollowup} onChange={e => setFupForm({ ...fupForm, nextFollowup: e.target.value })} style={inputStyle()} /></Field>
          <button onClick={addFollowup} style={btnStyle(C.success)}>{T.saveFollowup}</button>
        </Modal>
      )}

      {/* View Modal */}
      {viewModal && (
        <Modal title={`${T.leadFile} — ${viewModal.name}`} onClose={() => setViewModal(null)} wide>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 20 }}>
            {[[T.phone, viewModal.phone], [T.source, viewModal.source], [T.course, viewModal.course], [T.responsible, viewModal.assignedTo || "—"], [T.date, viewModal.createdAt], [T.nextFollowupDate, viewModal.nextFollowup || "—"]].map(([k, v]) => (
              <div key={k} style={{ background: C.bg, borderRadius: 10, padding: "10px 14px" }}>
                <div style={{ fontSize: 10, color: C.muted, fontWeight: 700, marginBottom: 3 }}>{k}</div>
                <div style={{ fontSize: 13, fontWeight: 600 }}>{v}</div>
              </div>
            ))}
          </div>
          {viewModal.notes && <div style={{ background: C.bg, borderRadius: 10, padding: "10px 14px", marginBottom: 20, fontSize: 13 }}>{viewModal.notes}</div>}
          <h4 style={{ margin: "0 0 12px", fontSize: 13, color: C.primary }}>{T.followupHistory} ({leadFups(viewModal.id).length})</h4>
          <div style={{ display: "flex", flexDirection: "column", gap: 10, maxHeight: 280, overflowY: "auto" }}>
            {leadFups(viewModal.id).length === 0
              ? <div style={{ color: C.muted, fontSize: 13, textAlign: "center", padding: 20 }}>{T.noFollowupsYet}</div>
              : leadFups(viewModal.id).map(f => (
                <div key={f.id} style={{ background: C.bg, borderRadius: 12, padding: "12px 16px" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                    <div style={{ display: "flex", gap: 8 }}>
                      <Tag label={f.channel} color={C.primary} bg="#E8F4F8" />
                      <Tag label={f.outcome} color={C.muted} bg="#eee" />
                    </div>
                    <span style={{ fontSize: 11, color: C.muted }}>{f.date} · {f.by}</span>
                  </div>
                  <div style={{ fontSize: 13 }}>{f.notes}</div>
                  {f.nextFollowup && <div style={{ fontSize: 11, color: C.accent, marginTop: 4 }}>📅 {f.nextFollowup}</div>}
                </div>
              ))}
          </div>
        </Modal>
      )}
    </div>
  )
}

// ─── FOLLOW-UPS ───────────────────────────────────────────────
function FollowupsTab({ followups, leads, T }) {
  const [dateFilter, setDateFilter] = useState("today")
  const fups = followups.filter(f => {
    if (dateFilter === "today") return f.date === now()
    if (dateFilter === "week") { const d = new Date(); d.setDate(d.getDate() - 7); return new Date(f.date) >= d }
    return true
  }).sort((a, b) => new Date(b.date) - new Date(a.date))
  const getLead = id => leads.find(l => l.id === id)

  return (
    <div>
      <div style={{ display: "flex", gap: 10, marginBottom: 18 }}>
        {[["today", T.today], ["week", T.lastWeek], ["all", T.all]].map(([v, l]) => (
          <button key={v} onClick={() => setDateFilter(v)} style={{ background: dateFilter === v ? C.primary : C.bg, color: dateFilter === v ? "#fff" : C.muted, border: `1.5px solid ${dateFilter === v ? C.primary : C.border}`, borderRadius: 20, padding: "7px 18px", fontSize: 12, fontWeight: 700, cursor: "pointer", fontFamily: "inherit" }}>{l}</button>
        ))}
        <span style={{ color: C.muted, fontSize: 13, alignSelf: "center", marginRight: "auto" }}>{fups.length}</span>
      </div>
      <div style={{ background: C.card, borderRadius: 14, overflow: "hidden", boxShadow: "0 2px 10px rgba(0,0,0,0.05)" }}>
        {fups.length === 0
          ? <div style={{ textAlign: "center", padding: 60, color: C.muted }}>{T.noFollowups}</div>
          : (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead style={{ background: C.bg }}>
                <tr style={{ color: C.muted, fontWeight: 700, fontSize: 11 }}>
                  {[T.date, T.fullName, T.contactChannel, T.outcome, T.notes, T.nextFollowup, T.by].map((h, i) => (
                    <th key={i} style={{ padding: "12px 14px", textAlign: "right" }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {fups.map(f => {
                  const lead = getLead(f.leadId)
                  return (
                    <tr key={f.id} style={{ borderTop: `1px solid ${C.border}` }}>
                      <td style={{ padding: "12px 14px", color: C.muted, whiteSpace: "nowrap" }}>{f.date}</td>
                      <td style={{ padding: "12px 14px", fontWeight: 700 }}>{lead?.name || "—"}<div style={{ fontSize: 11, color: C.muted }}>{lead?.phone}</div></td>
                      <td style={{ padding: "12px 14px" }}><Tag label={f.channel} color={C.primary} bg="#E8F4F8" /></td>
                      <td style={{ padding: "12px 14px" }}><Tag label={f.outcome} color={C.muted} bg="#eee" /></td>
                      <td style={{ padding: "12px 14px", color: C.muted, maxWidth: 180, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.notes}</td>
                      <td style={{ padding: "12px 14px", color: C.muted, fontSize: 12 }}>{f.nextFollowup || "—"}</td>
                      <td style={{ padding: "12px 14px" }}><Tag label={f.by || "admin"} color={C.muted} bg="#eee" /></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
      </div>
    </div>
  )
}

// ─── BOOKINGS ─────────────────────────────────────────────────
function BookingsTab({ bookings, setBookings, leads, save, role, lang, T }) {
  const COURSES  = getCourses()
  const PAYMENTS = getPayments(T)
  const [modal, setModal] = useState(false)
  const [search, setSearch] = useState("")
  const emptyForm = { date: now(), studentName: "", course: COURSES[0], amount: "", paymentMethod: PAYMENTS[0], notes: "", leadId: "" }
  const [form, setForm] = useState(emptyForm)

  const add = () => {
    if (!form.studentName || !form.amount) return alert(lang === "ar" ? "الاسم والمبلغ مطلوبين" : "Name and amount are required")
    const next = [{ id: uid(), ...form }, ...bookings]
    setBookings(next); save("bookings", next); setModal(false); setForm(emptyForm)
  }

  const del = (id) => {
    if (!confirm(T.confirmDeleteBooking)) return
    const next = bookings.filter(b => b.id !== id)
    setBookings(next); save("bookings", next)
  }

  const total    = bookings.reduce((s, b) => s + (+b.amount || 0), 0)
  const filtered = [...bookings].filter(b => b.studentName?.toLowerCase().includes(search.toLowerCase()) || b.course?.toLowerCase().includes(search.toLowerCase())).sort((a, b) => new Date(b.date) - new Date(a.date))

  return (
    <div>
      <div style={{ display: "flex", gap: 10, marginBottom: 18, alignItems: "center" }}>
        <input value={search} onChange={e => setSearch(e.target.value)} placeholder={`🔍  ${T.search}`} style={{ ...inputStyle(), flex: 1 }} />
        {role !== "telesales" && <div style={{ fontSize: 16, fontWeight: 900, color: C.success, whiteSpace: "nowrap" }}>{T.total}: {fmt(total, lang)}</div>}
        <button onClick={() => setModal(true)} style={btnStyle(C.success, false)}>{T.newBooking}</button>
      </div>

      <div style={{ background: C.card, borderRadius: 14, overflow: "hidden", boxShadow: "0 2px 10px rgba(0,0,0,0.05)" }}>
        {filtered.length === 0
          ? <div style={{ textAlign: "center", padding: 60, color: C.muted }}>{T.noBookings}</div>
          : (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead style={{ background: C.bg }}>
                <tr style={{ color: C.muted, fontWeight: 700, fontSize: 11 }}>
                  {[T.studentName, T.course, T.date, T.paymentMethod, role !== "telesales" ? T.amount : "", ""].map((h, i) => (
                    <th key={i} style={{ padding: "12px 14px", textAlign: "right" }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {filtered.map(b => (
                  <tr key={b.id} style={{ borderTop: `1px solid ${C.border}` }}>
                    <td style={{ padding: "12px 14px", fontWeight: 700 }}>{b.studentName}</td>
                    <td style={{ padding: "12px 14px", color: C.muted, maxWidth: 140, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{b.course}</td>
                    <td style={{ padding: "12px 14px", color: C.muted }}>{b.date}</td>
                    <td style={{ padding: "12px 14px" }}><Tag label={b.paymentMethod} color={C.primary} bg="#E8F4F8" /></td>
                    {role !== "telesales" && <td style={{ padding: "12px 14px", fontWeight: 800, color: C.success }}>{fmt(b.amount, lang)}</td>}
                    <td style={{ padding: "12px 14px" }}>
                      {role === "admin" && <button onClick={() => del(b.id)} style={{ background: "none", border: "none", color: C.danger, cursor: "pointer", fontSize: 15 }}>🗑</button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </div>

      {modal && (
        <Modal title={T.newBooking} onClose={() => setModal(false)}>
          <Field label={T.studentName}><input value={form.studentName} onChange={e => setForm({ ...form, studentName: e.target.value })} style={inputStyle()} /></Field>
          <Field label={T.course}><select value={form.course} onChange={e => setForm({ ...form, course: e.target.value })} style={inputStyle()}>{COURSES.map(c => <option key={c}>{c}</option>)}</select></Field>
          <div style={{ display: "flex", gap: "4%", flexWrap: "wrap" }}>
            <Field label={`${T.amount} (EGP)`} half><input type="number" value={form.amount} onChange={e => setForm({ ...form, amount: e.target.value })} style={inputStyle()} placeholder="750" /></Field>
            <Field label={T.paymentMethod} half><select value={form.paymentMethod} onChange={e => setForm({ ...form, paymentMethod: e.target.value })} style={inputStyle()}>{PAYMENTS.map(p => <option key={p}>{p}</option>)}</select></Field>
          </div>
          <Field label={T.date}><input type="date" value={form.date} onChange={e => setForm({ ...form, date: e.target.value })} style={inputStyle()} /></Field>
          <Field label={`${T.linkToLead} (${T.optional})`}>
            <select value={form.leadId} onChange={e => setForm({ ...form, leadId: e.target.value })} style={inputStyle()}>
              <option value="">{T.selectLead}</option>
              {leads.filter(l => l.status !== "enrolled").map(l => <option key={l.id} value={l.id}>{l.name} · {l.phone}</option>)}
            </select>
          </Field>
          <button onClick={add} style={btnStyle(C.success)}>{T.confirmBooking}</button>
        </Modal>
      )}
    </div>
  )
}

// ─── EXPENSES ─────────────────────────────────────────────────
function ExpensesTab({ expenses, setExpenses, save, lang, T }) {
  const CATS = getExpenseCats(T)
  const CAT_COLORS = { [CATS[0]]: C.accent, [CATS[1]]: C.primary, [CATS[2]]: C.purple, [CATS[3]]: C.success, [CATS[4]]: "#E84585", [CATS[5]]: C.muted }
  const [modal, setModal] = useState(false)
  const emptyForm = { date: now(), category: CATS[0], description: "", amount: "" }
  const [form, setForm] = useState(emptyForm)

  const add = () => {
    if (!form.description || !form.amount) return alert(lang === "ar" ? "الوصف والمبلغ مطلوبين" : "Description and amount are required")
    const next = [{ id: uid(), ...form }, ...expenses]
    setExpenses(next); save("expenses", next); setModal(false); setForm(emptyForm)
  }

  const del = (id) => {
    if (!confirm(T.confirmDeleteExpense)) return
    const next = expenses.filter(e => e.id !== id)
    setExpenses(next); save("expenses", next)
  }

  const total  = expenses.reduce((s, e) => s + (+e.amount || 0), 0)
  const sorted = [...expenses].sort((a, b) => new Date(b.date) - new Date(a.date))

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 18 }}>
        <div style={{ fontSize: 17, fontWeight: 900, color: C.danger }}>{T.totalExpenses}: {fmt(total, lang)}</div>
        <button onClick={() => setModal(true)} style={btnStyle(C.danger, false)}>{T.newExpense}</button>
      </div>
      <div style={{ background: C.card, borderRadius: 14, overflow: "hidden", boxShadow: "0 2px 10px rgba(0,0,0,0.05)" }}>
        {sorted.length === 0
          ? <div style={{ textAlign: "center", padding: 60, color: C.muted }}>{T.noExpenses}</div>
          : (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead style={{ background: C.bg }}>
                <tr style={{ color: C.muted, fontWeight: 700, fontSize: 11 }}>
                  {[T.date, T.category, T.description, T.amount, ""].map((h, i) => (
                    <th key={i} style={{ padding: "12px 14px", textAlign: "right" }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sorted.map(e => (
                  <tr key={e.id} style={{ borderTop: `1px solid ${C.border}` }}>
                    <td style={{ padding: "12px 14px", color: C.muted }}>{e.date}</td>
                    <td style={{ padding: "12px 14px" }}><Tag label={e.category} color={CAT_COLORS[e.category] || C.muted} bg={(CAT_COLORS[e.category] || C.muted) + "20"} /></td>
                    <td style={{ padding: "12px 14px", fontWeight: 600 }}>{e.description}</td>
                    <td style={{ padding: "12px 14px", fontWeight: 800, color: C.danger }}>{fmt(e.amount, lang)}</td>
                    <td style={{ padding: "12px 14px" }}><button onClick={() => del(e.id)} style={{ background: "none", border: "none", color: C.danger, cursor: "pointer", fontSize: 15 }}>🗑</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </div>
      {modal && (
        <Modal title={T.newExpense} onClose={() => setModal(false)}>
          <Field label={T.category}><select value={form.category} onChange={e => setForm({ ...form, category: e.target.value })} style={inputStyle()}>{CATS.map(c => <option key={c}>{c}</option>)}</select></Field>
          <Field label={T.description}><input value={form.description} onChange={e => setForm({ ...form, description: e.target.value })} style={inputStyle()} placeholder={T.expensePlaceholder} /></Field>
          <Field label={`${T.amount} (EGP)`}><input type="number" value={form.amount} onChange={e => setForm({ ...form, amount: e.target.value })} style={inputStyle()} placeholder="0" /></Field>
          <Field label={T.date}><input type="date" value={form.date} onChange={e => setForm({ ...form, date: e.target.value })} style={inputStyle()} /></Field>
          <button onClick={add} style={btnStyle(C.danger)}>{T.saveExpense}</button>
        </Modal>
      )}
    </div>
  )
}

// ─── REPORTS ──────────────────────────────────────────────────
function ReportsTab({ bookings, expenses, leads, lang, T }) {
  const [year, setYear] = useState(new Date().getFullYear())
  const monthData = T.months.map((name, m) => {
    const rev = bookings.filter(b => { const d = new Date(b.date); return d.getMonth() === m && d.getFullYear() === year }).reduce((s, b) => s + (+b.amount || 0), 0)
    const exp = expenses.filter(e => { const d = new Date(e.date); return d.getMonth() === m && d.getFullYear() === year }).reduce((s, e) => s + (+e.amount || 0), 0)
    const lc  = leads.filter(l => { const d = new Date(l.createdAt); return d.getMonth() === m && d.getFullYear() === year }).length
    const en  = leads.filter(l => { const d = new Date(l.createdAt); return d.getMonth() === m && d.getFullYear() === year && l.status === "enrolled" }).length
    return { name, rev, exp, profit: rev - exp, leads: lc, enrolled: en, conv: lc ? ((en / lc) * 100).toFixed(0) : 0 }
  })
  const tRev = monthData.reduce((s, m) => s + m.rev, 0)
  const tExp = monthData.reduce((s, m) => s + m.exp, 0)
  const tLeads    = monthData.reduce((s, m) => s + m.leads, 0)
  const tEnrolled = monthData.reduce((s, m) => s + m.enrolled, 0)

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
        <select value={year} onChange={e => setYear(+e.target.value)} style={{ ...inputStyle(), width: "auto" }}>
          {[2024, 2025, 2026, 2027].map(y => <option key={y}>{y}</option>)}
        </select>
        <span style={{ color: C.muted, fontSize: 13 }}>{T.yearlyReport}</span>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 14 }}>
        <KPI label={T.totalRevenue} value={fmt(tRev, lang)} color={C.success} icon="↑" />
        <KPI label={T.totalExpensesKPI} value={fmt(tExp, lang)} color={C.danger} icon="↓" />
        <KPI label={T.netProfit} value={fmt(tRev - tExp, lang)} color={tRev - tExp >= 0 ? C.success : C.danger} icon="◈" />
        <KPI label={T.conversionRate} value={tLeads ? `${((tEnrolled / tLeads) * 100).toFixed(0)}%` : "—"} color={C.primary} icon="◎" sub={`${tEnrolled} / ${tLeads} ${T.tabLeads}`} />
      </div>

      <div style={{ background: C.card, borderRadius: 14, padding: 22, boxShadow: "0 2px 10px rgba(0,0,0,0.05)" }}>
        <h4 style={{ margin: "0 0 18px", color: C.primary, fontSize: 13, fontWeight: 800 }}>{T.plReport}</h4>
        <ResponsiveContainer width="100%" height={200}>
          <BarChart data={monthData} barGap={3}>
            <XAxis dataKey="name" tick={{ fontSize: 9, fill: C.muted }} axisLine={false} tickLine={false} />
            <YAxis yAxisId="money" tick={{ fontSize: 9, fill: C.muted }} axisLine={false} tickLine={false} tickFormatter={v => `${(v / 1000).toFixed(0)}k`} />
            <YAxis yAxisId="pct" orientation="left" tick={{ fontSize: 9, fill: C.muted }} axisLine={false} tickLine={false} tickFormatter={v => `${v}%`} />
            <Tooltip contentStyle={{ borderRadius: 10, fontSize: 11 }} formatter={(v, n) => n === T.conversionRate ? `${v}%` : fmt(v, lang)} />
            <Bar yAxisId="money" dataKey="rev" fill={C.success} radius={[5, 5, 0, 0]} name={T.revenue} />
            <Bar yAxisId="money" dataKey="exp" fill={C.danger} radius={[5, 5, 0, 0]} name={T.expenses} opacity={0.7} />
            <Line yAxisId="pct" type="monotone" dataKey="conv" stroke={C.accent} strokeWidth={2} dot={{ r: 3, fill: C.accent }} name={T.conversionRate} />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div style={{ background: C.card, borderRadius: 14, overflow: "hidden", boxShadow: "0 2px 10px rgba(0,0,0,0.05)" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead style={{ background: C.bg }}>
            <tr style={{ color: C.muted, fontWeight: 700, fontSize: 11 }}>
              {[T.month, T.leads, T.enrolled, T.conversion, T.revenue, T.expenses, T.profit, T.margin].map((h, i) => (
                <th key={i} style={{ padding: "12px 14px", textAlign: "right" }}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {monthData.map((m, i) => (
              <tr key={i} style={{ borderTop: `1px solid ${C.border}`, opacity: m.rev === 0 && m.exp === 0 && m.leads === 0 ? 0.35 : 1 }}>
                <td style={{ padding: "11px 14px", fontWeight: 700 }}>{m.name}</td>
                <td style={{ padding: "11px 14px", color: C.muted }}>{m.leads}</td>
                <td style={{ padding: "11px 14px", color: C.success, fontWeight: 600 }}>{m.enrolled}</td>
                <td style={{ padding: "11px 14px" }}><span style={{ color: +m.conv >= 50 ? C.success : +m.conv >= 25 ? C.accent : C.muted, fontWeight: 700 }}>{m.leads ? `${m.conv}%` : "—"}</span></td>
                <td style={{ padding: "11px 14px", color: C.success, fontWeight: 700 }}>{fmt(m.rev, lang)}</td>
                <td style={{ padding: "11px 14px", color: C.danger, fontWeight: 700 }}>{fmt(m.exp, lang)}</td>
                <td style={{ padding: "11px 14px", fontWeight: 800, color: m.profit >= 0 ? C.success : C.danger }}>{fmt(m.profit, lang)}</td>
                <td style={{ padding: "11px 14px" }}><span style={{ color: m.rev > 0 ? (m.profit / m.rev >= 0.5 ? C.success : C.accent) : C.muted, fontWeight: 700 }}>{m.rev > 0 ? `${(m.profit / m.rev * 100).toFixed(0)}%` : "—"}</span></td>
              </tr>
            ))}
            <tr style={{ borderTop: `2px solid ${C.primary}`, background: C.bg, fontWeight: 900 }}>
              <td style={{ padding: "13px 14px" }}>{T.grandTotal}</td>
              <td style={{ padding: "13px 14px" }}>{tLeads}</td>
              <td style={{ padding: "13px 14px", color: C.success }}>{tEnrolled}</td>
              <td style={{ padding: "13px 14px", color: C.primary }}>{tLeads ? `${((tEnrolled / tLeads) * 100).toFixed(0)}%` : "—"}</td>
              <td style={{ padding: "13px 14px", color: C.success }}>{fmt(tRev, lang)}</td>
              <td style={{ padding: "13px 14px", color: C.danger }}>{fmt(tExp, lang)}</td>
              <td style={{ padding: "13px 14px", color: tRev - tExp >= 0 ? C.success : C.danger }}>{fmt(tRev - tExp, lang)}</td>
              <td style={{ padding: "13px 14px", color: C.primary }}>{tRev ? `${((tRev - tExp) / tRev * 100).toFixed(0)}%` : "—"}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ─── MAIN APP ─────────────────────────────────────────────────
export default function App() {
  const [lang,      setLang]      = useState(() => localStorage.getItem("tet_lang") || "ar")
  const [role,      setRole]      = useState(null)
  const [tab,       setTab]       = useState("dashboard")
  const [leads,     setLeads]     = useState([])
  const [bookings,  setBookings]  = useState([])
  const [expenses,  setExpenses]  = useState([])
  const [followups, setFollowups] = useState([])
  const [loading,   setLoading]   = useState(true)

  const T = translations[lang]

  const save = useCallback((key, data) => {
    storage.set(key, JSON.stringify(data))
  }, [])

  // Persist language choice
  useEffect(() => {
    localStorage.setItem("tet_lang", lang)
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr"
    document.documentElement.lang = lang
  }, [lang])

  // Load data
  useEffect(() => {
    try {
      const keys    = ["leads", "bookings", "expenses", "followups"]
      const setters = [setLeads, setBookings, setExpenses, setFollowups]
      keys.forEach((k, i) => {
        const r = storage.get(k)
        if (r) setters[i](JSON.parse(r.value))
      })
    } catch (_) {}
    setLoading(false)
  }, [])

  const ROLES   = getRoles(T)
  const ALL_TABS = getAllTabs(T)

  const handleLogin = (r) => {
    setRole(r)
    setTab(ROLES[r].tabs[0])
  }

  useEffect(() => {
    if (role) {
      if (!ROLES[role].tabs.includes(tab)) setTab(ROLES[role].tabs[0])
    }
  }, [role, lang])

  const pendingFups = leads.filter(l => l.nextFollowup && l.nextFollowup <= now() && l.status !== "enrolled" && l.status !== "lost").length
  const tabs = ALL_TABS.filter(t => role && ROLES[role].tabs.includes(t.id))

  const tabProps = { leads, setLeads, bookings, setBookings, expenses, setExpenses, followups, setFollowups, save, role, lang, T }

  if (loading) return (
    <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100vh", background: C.bg, fontFamily: "'Tajawal', sans-serif", color: C.primary, fontSize: 18, fontWeight: 700 }}>
      {translations[lang].loading}
    </div>
  )

  if (!role) return <Login onLogin={handleLogin} lang={lang} setLang={setLang} T={T} />

  return (
    <div style={{ display: "flex", height: "100vh", background: C.bg, fontFamily: "'Tajawal', sans-serif", color: C.text, overflow: "hidden" }}>
      {/* Sidebar */}
      <div style={{ width: 210, background: C.primary, display: "flex", flexDirection: "column", padding: "24px 0", flexShrink: 0 }}>
        <div style={{ padding: "0 18px 22px", borderBottom: "1px solid rgba(255,255,255,0.1)" }}>
          <div style={{ fontSize: 10, color: "rgba(255,255,255,0.45)", letterSpacing: 2, marginBottom: 4, textTransform: "uppercase" }}>{T.appName}</div>
          <div style={{ fontSize: 15, fontWeight: 900, color: "#fff" }}>{T.appSubtitle}</div>
          <div style={{ marginTop: 10, display: "flex", gap: 8, alignItems: "center" }}>
            <div style={{ background: ROLES[role].color + "40", borderRadius: 20, padding: "3px 10px", display: "inline-flex", alignItems: "center", gap: 5 }}>
              <span style={{ fontSize: 11, color: "#fff", fontWeight: 700 }}>{ROLES[role].icon} {ROLES[role].label}</span>
            </div>
          </div>
        </div>

        <nav style={{ flex: 1, padding: "16px 10px", display: "flex", flexDirection: "column", gap: 3 }}>
          {tabs.map(t => (
            <button key={t.id} onClick={() => setTab(t.id)} style={{
              background: tab === t.id ? "rgba(255,255,255,0.15)" : "transparent",
              border: "none", borderRadius: 10, padding: "11px 14px",
              color: tab === t.id ? "#fff" : "rgba(255,255,255,0.5)",
              fontFamily: "'Tajawal', sans-serif", fontSize: 14,
              fontWeight: tab === t.id ? 700 : 500,
              cursor: "pointer", display: "flex", alignItems: "center",
              gap: 10, textAlign: lang === "ar" ? "right" : "left", transition: "all 0.12s",
            }}>
              <span>{t.icon}</span>
              {t.label}
              {t.id === "followups" && pendingFups > 0 && (
                <span style={{ background: C.danger, color: "#fff", borderRadius: 20, padding: "1px 7px", fontSize: 10, fontWeight: 800, marginInlineStart: "auto" }}>{pendingFups}</span>
              )}
              {tab === t.id && <div style={{ width: 3, height: 14, background: C.accent, borderRadius: 2, marginInlineStart: "auto" }} />}
            </button>
          ))}
        </nav>

        <div style={{ padding: "16px 12px", borderTop: "1px solid rgba(255,255,255,0.1)", display: "flex", flexDirection: "column", gap: 8 }}>
          {/* Lang toggle */}
          <button
            onClick={() => setLang(lang === "ar" ? "en" : "ar")}
            style={{ background: "rgba(255,255,255,0.12)", border: "none", borderRadius: 8, padding: "7px 14px", color: "rgba(255,255,255,0.8)", fontFamily: "'Tajawal', sans-serif", fontSize: 12, fontWeight: 800, cursor: "pointer", letterSpacing: 1 }}
          >
            {lang === "ar" ? "🌐 English" : "🌐 عربي"}
          </button>
          <button
            onClick={() => setRole(null)}
            style={{ background: "rgba(255,255,255,0.08)", border: "none", borderRadius: 8, padding: "7px 14px", color: "rgba(255,255,255,0.5)", fontFamily: "'Tajawal', sans-serif", fontSize: 12, cursor: "pointer" }}
          >
            {T.changeRole}
          </button>
          <div style={{ fontSize: 10, color: "rgba(255,255,255,0.3)", textAlign: "center" }}>
            {leads.length} {T.studentsCount} · {expenses.length} {T.expensesCount}
          </div>
        </div>
      </div>

      {/* Content */}
      <div style={{ flex: 1, overflow: "auto", padding: 26 }}>
        <div style={{ marginBottom: 22 }}>
          <h2 style={{ margin: 0, fontSize: 20, fontWeight: 900, color: C.primary }}>
            {ALL_TABS.find(t => t.id === tab)?.label}
          </h2>
          <div style={{ fontSize: 11, color: C.muted, marginTop: 3 }}>
            {new Date().toLocaleDateString(lang === "ar" ? "ar-EG" : "en-US", { weekday: "long", year: "numeric", month: "long", day: "numeric" })}
          </div>
        </div>

        {tab === "dashboard"  && <Dashboard  {...tabProps} />}
        {tab === "leads"      && <LeadsTab   {...tabProps} />}
        {tab === "followups"  && <FollowupsTab {...tabProps} />}
        {tab === "bookings"   && <BookingsTab {...tabProps} />}
        {tab === "expenses"   && <ExpensesTab {...tabProps} />}
        {tab === "reports"    && <ReportsTab  {...tabProps} />}
      </div>
    </div>
  )
}
