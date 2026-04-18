// components/UI.jsx — Shared UI components
import { COLORS as C } from '../constants'

export const inputStyle = {
  width: "100%", padding: "10px 12px", borderRadius: 10,
  border: `1.5px solid ${C.border}`, fontSize: 14, color: C.text,
  background: C.bg, outline: "none", fontFamily: "inherit",
  boxSizing: "border-box", direction: "rtl",
}

export const btnStyle = (bg = C.primary, full = true) => ({
  background: bg, color: "#fff", border: "none", borderRadius: 10,
  padding: "11px 20px", fontSize: 13, fontWeight: 700, cursor: "pointer",
  width: full ? "100%" : "auto", fontFamily: "inherit", marginTop: full ? 8 : 0,
})

export function Field({ label, children, half }) {
  return (
    <div style={{ marginBottom: 14, width: half ? "48%" : "100%" }}>
      <label style={{
        display: "block", fontSize: 11, fontWeight: 700, color: C.muted,
        marginBottom: 5, textTransform: "uppercase", letterSpacing: 0.5,
      }}>
        {label}
      </label>
      {children}
    </div>
  )
}

export function Modal({ title, onClose, children, wide }) {
  return (
    <div
      style={{
        position: "fixed", inset: 0, background: "rgba(13,79,99,0.4)",
        backdropFilter: "blur(4px)", zIndex: 1000, display: "flex",
        alignItems: "center", justifyContent: "center", padding: 16,
      }}
      onClick={onClose}
    >
      <div
        style={{
          background: C.card, borderRadius: 20, padding: "26px 30px",
          width: "100%", maxWidth: wide ? 680 : 480,
          maxHeight: "90vh", overflowY: "auto",
          boxShadow: "0 24px 60px rgba(0,0,0,0.18)",
        }}
        onClick={e => e.stopPropagation()}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 22 }}>
          <h3 style={{ margin: 0, fontSize: 17, fontWeight: 800, color: C.primary }}>{title}</h3>
          <button onClick={onClose} style={{ background: "none", border: "none", fontSize: 20, cursor: "pointer", color: C.muted }}>✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}

export function KPI({ label, value, sub, color, icon }) {
  return (
    <div style={{
      background: C.card, borderRadius: 14, padding: "18px 20px",
      boxShadow: "0 2px 10px rgba(0,0,0,0.05)", borderTop: `4px solid ${color}`,
      display: "flex", flexDirection: "column", gap: 6,
    }}>
      <div style={{ fontSize: 20, color }}>{icon}</div>
      <div style={{ fontSize: 22, fontWeight: 900, color: C.text, letterSpacing: -0.5 }}>{value}</div>
      <div style={{ fontSize: 12, color: C.muted }}>{label}</div>
      {sub && <div style={{ fontSize: 11, color: C.muted, marginTop: -3 }}>{sub}</div>}
    </div>
  )
}

export function Tag({ label, color, bg }) {
  return (
    <span style={{
      background: bg || "#eee", color: color || C.muted,
      borderRadius: 20, padding: "3px 10px", fontSize: 11,
      fontWeight: 700, whiteSpace: "nowrap",
    }}>
      {label}
    </span>
  )
}
