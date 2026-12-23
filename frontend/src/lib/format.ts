const nf = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2 })
const cf = new Intl.NumberFormat('en-GB', { notation: 'compact', maximumFractionDigits: 1 })

export function num(v: unknown, digits = 2): string {
  if (v === null || v === undefined || v === '') return '—'
  const n = typeof v === 'number' ? v : Number(v)
  if (!Number.isFinite(n)) return String(v)
  if (Math.abs(n) >= 1e6) return cf.format(n)
  return new Intl.NumberFormat('en-GB', { maximumFractionDigits: digits }).format(n)
}
export const int = (v: number | null | undefined) => (v === null || v === undefined ? '—' : nf.format(Math.round(v)))
export const pct = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined ? '—' : `${(v * 100).toFixed(digits)}%`

export function bytes(n: number | null | undefined): string {
  if (n === null || n === undefined) return '—'
  const u = ['B', 'KB', 'MB', 'GB']
  let i = 0
  let x = n
  while (x >= 1024 && i < u.length - 1) {
    x /= 1024
    i++
  }
  return `${x.toFixed(i ? 1 : 0)} ${u[i]}`
}

/** Backend timestamps are UTC; SQLite returns them without an offset, so treat naive values as UTC. */
export function parseTs(iso: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + 'Z')
}

export function date(iso: string | null | undefined, withTime = true): string {
  if (!iso) return '—'
  const d = parseTs(iso)
  return d.toLocaleString('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    ...(withTime ? { hour: '2-digit', minute: '2-digit' } : {}),
  })
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return '—'
  const s = (Date.now() - parseTs(iso).getTime()) / 1000
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  if (s < 86400 * 30) return `${Math.floor(s / 86400)} d ago`
  return date(iso, false)
}

export function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '—'
  if (ms < 1000) return `${ms} ms`
  if (ms < 60000) return `${(ms / 1000).toFixed(1)} s`
  return `${Math.floor(ms / 60000)} min ${Math.round((ms % 60000) / 1000)} s`
}

export const titleCase = (s: string) => s.replace(/[_-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())

const ALGORITHM_NAMES: Record<string, string> = {
  logistic_regression: 'Logistic regression',
  linear_regression: 'Linear regression',
  random_forest: 'Random forest',
  kmeans: 'K-Means',
  torch_mlp: 'PyTorch MLP',
  keras_mlp: 'Keras MLP',
  ridge: 'Ridge regression',
}

export function algorithmName(id: string): string {
  return ALGORITHM_NAMES[id] ?? titleCase(id)
}
