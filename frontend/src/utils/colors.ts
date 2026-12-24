/** Deterministic palette index for speakers and voices. */
const TONES = 6

export function toneIndex(key: string): number {
  let hash = 0
  for (let i = 0; i < key.length; i += 1) {
    hash = (hash * 31 + key.charCodeAt(i)) >>> 0
  }
  return hash % TONES
}

export function toneClass(key: string): string {
  return `tone-${toneIndex(key)}`
}

export function voiceInitials(name: string): string {
  const trimmed = (name || '').trim()
  if (!trimmed) return '声'
  if (/^[\u4e00-\u9fff]/.test(trimmed)) return trimmed.slice(0, 1)
  return trimmed.slice(0, 2).toUpperCase()
}
