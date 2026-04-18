// storage.js — localStorage wrapper
// Mimics the Claude artifact storage API for easy portability

const storage = {
  get: (key) => {
    try {
      const val = localStorage.getItem(`tet_bos_${key}`)
      return val !== null ? { value: val } : null
    } catch {
      return null
    }
  },
  set: (key, value) => {
    try {
      localStorage.setItem(`tet_bos_${key}`, value)
      return true
    } catch {
      return null
    }
  },
  delete: (key) => {
    try {
      localStorage.removeItem(`tet_bos_${key}`)
      return true
    } catch {
      return null
    }
  },
}

export default storage
