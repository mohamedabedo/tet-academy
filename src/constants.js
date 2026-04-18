// constants.js

export const COLORS = {
  primary: "#0D4F63",
  accent:  "#E8A045",
  success: "#2D9B6F",
  danger:  "#D94F4F",
  bg:      "#F5F3EE",
  card:    "#FFFFFF",
  text:    "#1C1C2E",
  muted:   "#8A8A9A",
  border:  "#E8E6E0",
  purple:  "#7B5EA7",
  orange:  "#E8761A",
}

export const ROLES = {
  admin: {
    label: "أدمن",
    pin:   "1234",
    color: "#0D4F63",
    icon:  "◈",
    tabs:  ["dashboard", "leads", "followups", "bookings", "expenses", "reports"],
  },
  telesales: {
    label: "تيلي سيلز",
    pin:   "0000",
    color: "#2D9B6F",
    icon:  "◎",
    tabs:  ["leads", "followups", "bookings"],
  },
  finance: {
    label: "فايننس",
    pin:   "5678",
    color: "#E8A045",
    icon:  "↑",
    tabs:  ["dashboard", "bookings", "expenses", "reports"],
  },
}

export const LEAD_STAGES = [
  { id: "new",        label: "جديد",        color: "#8A8A9A", bg: "#F0F0F0" },
  { id: "contacted",  label: "تم التواصل",  color: "#0D4F63", bg: "#E8F4F8" },
  { id: "interested", label: "مهتم",        color: "#7B5EA7", bg: "#F0EBF8" },
  { id: "offered",    label: "عرض أُرسل",   color: "#E8A045", bg: "#FDF3E3" },
  { id: "enrolled",   label: "مسجّل ✓",     color: "#2D9B6F", bg: "#E8F5EF" },
  { id: "lost",       label: "خسارة ✗",     color: "#D94F4F", bg: "#FDEAEA" },
]

export const COURSES = [
  "American English Pronunciation",
  "English Shortcuts",
  "Everyday Conversations – Private",
  "Everyday Conversations – Group",
  "Learn English Without Learning English",
  "أخرى",
]

export const SOURCES         = ["فيسبوك", "إنستجرام", "تيك توك", "واتساب", "إحالة صاحب", "يوتيوب", "أخرى"]
export const CHANNELS        = ["واتساب", "مكالمة", "DM إنستجرام", "DM فيسبوك", "تيك توك", "أخرى"]
export const OUTCOMES        = ["تم التواصل – مهتم", "تم التواصل – مش مهتم", "مش رد", "تم التسجيل", "مؤجل", "خسارة نهائية"]
export const PAYMENT_METHODS = ["فودافون كاش", "إنستا باي", "تحويل بنكي", "كاش", "Online"]
export const EXPENSE_CATS    = ["إعلانات وتسويق", "رواتب وأجور", "منصات وأدوات", "إنتاج محتوى", "مصاريف إدارية", "أخرى"]
export const MONTHS          = ["يناير","فبراير","مارس","أبريل","مايو","يونيو","يوليو","أغسطس","سبتمبر","أكتوبر","نوفمبر","ديسمبر"]

export const ALL_TABS = [
  { id: "dashboard",  label: "الداشبورد",  icon: "◈" },
  { id: "leads",      label: "اللـيدز",    icon: "◎" },
  { id: "followups",  label: "المتابعات",  icon: "↻" },
  { id: "bookings",   label: "الحجوزات",   icon: "✓" },
  { id: "expenses",   label: "المصاريف",   icon: "↓" },
  { id: "reports",    label: "التقارير",   icon: "≡" },
]

export const EXPENSE_COLORS = {
  "إعلانات وتسويق": "#E8A045",
  "رواتب وأجور":    "#0D4F63",
  "منصات وأدوات":   "#7B5EA7",
  "إنتاج محتوى":   "#2D9B6F",
  "مصاريف إدارية": "#E84585",
  "أخرى":           "#8A8A9A",
}
