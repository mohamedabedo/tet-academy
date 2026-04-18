# TET Academy — Business Operating System 🎓

نظام إدارة الأعمال الكامل لـ Trusted English Trainers Academy

---

## Features / المميزات

- 🔐 **Role-based access** — Admin, Tele-Sales, Finance (with PIN login)
- 📋 **CRM & Lead Pipeline** — Track leads from first contact to enrollment
- ↻ **Follow-up System** — Log every call/DM with outcome and next follow-up date
- ✓ **Bookings Management** — Record confirmed paid students
- ↓ **Expenses Tracker** — Track all spending by category
- 📊 **Reports & P&L** — Monthly profit/loss + conversion rate charts
- 🌐 **Bilingual (AR / EN)** — Switch language anytime from the sidebar

---

## Tech Stack

- **React 18** + **Vite**
- **Recharts** — Charts & data visualization
- **LocalStorage** — Data persistence (no backend needed)

---

## Getting Started

```bash
# 1. Install dependencies
npm install

# 2. Start development server
npm run dev

# 3. Build for production
npm run build
```

---

## Default PINs

| Role       | PIN  | Access |
|------------|------|--------|
| Admin      | 1234 | Everything |
| Tele-Sales | 0000 | Leads, Follow-ups, Bookings (no financials) |
| Finance    | 5678 | Dashboard, Bookings, Expenses, Reports |

> ⚠️ Change PINs before deployment — edit `ROLES` in `src/App.jsx`

---

## Project Structure

```
tet-bos/
├── src/
│   ├── App.jsx          ← Main app (all components)
│   ├── main.jsx         ← React entry point
│   ├── storage.js       ← localStorage wrapper
│   └── i18n/
│       └── translations.js  ← All AR/EN strings
├── index.html
├── vite.config.js
└── package.json
```

---

## Deployment

Works on any static hosting:
- **Vercel**: `vercel --prod`
- **Netlify**: drag & drop the `dist/` folder
- **GitHub Pages**: use `gh-pages` package

---

## Data Storage

All data is stored in the browser's `localStorage` under `tet_bos_*` keys.  
To export data, open DevTools → Application → Local Storage.

---

Built for TET Academy · Marketangy
