/** Time parsing/formatting shared by the editor, timeline and tests. */

export function formatTime(seconds: number, decimals = 3): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '00:00.000'
  const factor = 10 ** decimals
  const total = Math.round(seconds * factor) / factor
  const minutes = Math.floor(total / 60)
  const rest = total - minutes * 60
  const secs = Math.floor(rest)
  const frac = Math.round((rest - secs) * factor)
  const secStr = String(secs).padStart(2, '0')
  const base = `${String(minutes).padStart(2, '0')}:${secStr}`
  if (decimals <= 0) return base
  // Handle rounding that pushes the fractional part to 1.000.
  if (frac >= factor) return formatTime((minutes * 60 + secs + 1), decimals)
  return `${base}.${String(frac).padStart(decimals, '0')}`
}

/** Parse "mm:ss.SSS", "hh:mm:ss.SSS" or a plain number of seconds. Returns null when invalid. */
export function parseTime(input: string | number | null | undefined): number | null {
  if (input === null || input === undefined) return null
  if (typeof input === 'number') {
    return Number.isFinite(input) && input >= 0 ? Math.round(input * 1000) / 1000 : null
  }
  const raw = input.trim().replace('：', ':')
  if (!raw) return null
  if (!/^\d+(\.\d+)?$/.test(raw) && !/^\d+:\d{1,2}(\.\d+)?$/.test(raw) && !/^\d+:\d{1,2}:\d{1,2}(\.\d+)?$/.test(raw)) {
    return null
  }
  const parts = raw.split(':')
  let seconds = 0
  if (parts.length === 1) {
    seconds = Number(parts[0])
  } else if (parts.length === 2) {
    const [m, s] = parts.map(Number)
    if (s >= 60) return null
    seconds = m * 60 + s
  } else if (parts.length === 3) {
    const [h, m, s] = parts.map(Number)
    if (m >= 60 || s >= 60) return null
    seconds = h * 3600 + m * 60 + s
  } else {
    return null
  }
  if (!Number.isFinite(seconds) || seconds < 0) return null
  return Math.round(seconds * 1000) / 1000
}

/** Compact clock for player positions: mm:ss (or hh:mm:ss). */
export function formatClock(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '00:00'
  const total = Math.floor(seconds + 1e-6)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

export function formatSeconds(seconds: number | null | undefined, digits = 2): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return '—'
  return `${seconds.toFixed(digits)}s`
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso)
  const date = new Date(hasZone ? iso : `${iso}Z`)
  if (Number.isNaN(date.getTime())) return '—'
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function formatRange(start: number, end: number): string {
  return `${formatTime(start)} – ${formatTime(end)}`
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}
