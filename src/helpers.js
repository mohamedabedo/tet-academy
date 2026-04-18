// helpers.js

export const uid  = () => Math.random().toString(36).slice(2, 10)
export const now  = () => new Date().toISOString().split("T")[0]
export const fmt  = (n) => `${(+n || 0).toLocaleString("ar-EG")} ج`

import { LEAD_STAGES } from './constants'
export const stageOf = (id) => LEAD_STAGES.find(s => s.id === id) || LEAD_STAGES[0]
