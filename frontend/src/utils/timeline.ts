import type { Segment } from '@/types'

export interface Interval {
  id: string
  start: number
  end: number
  sort_order: number
}

/** Client-side mirror of the timeline overlap checks (used for instant feedback). */
export function findOverlapIssues(
  segments: Pick<Segment, 'id' | 'speaker_name' | 'start_time' | 'end_time'>[],
): string[] {
  const issues: string[] = []
  const ordered = [...segments].sort((a, b) => a.start_time - b.start_time || a.id.localeCompare(b.id))
  let prev: (typeof ordered)[number] | null = null
  for (const seg of ordered) {
    if (!Number.isFinite(seg.start_time) || !Number.isFinite(seg.end_time)) {
      issues.push(`「${seg.speaker_name}」的时间不是有效数字`)
      continue
    }
    if (seg.start_time < 0) issues.push(`「${seg.speaker_name}」的开始时间不能为负数`)
    if (seg.end_time <= seg.start_time + 1e-6) {
      issues.push(`「${seg.speaker_name}」的结束时间必须晚于开始时间`)
    }
    if (prev && seg.start_time < prev.end_time - 1e-3) {
      issues.push(
        `「${prev.speaker_name}」与「${seg.speaker_name}」时间重叠 ${(prev.end_time - seg.start_time).toFixed(3)} 秒`,
      )
    }
    prev = seg
  }
  return issues
}

/** Find the segment containing `time` (start inclusive, end exclusive). */
export function getActiveSegmentId(segments: Interval[], time: number): string | null {
  const ordered = [...segments].sort((a, b) => a.start - b.start || a.sort_order - b.sort_order)
  let active: string | null = null
  for (const seg of ordered) {
    if (time >= seg.start - 1e-4 && time < seg.end - 1e-4) active = seg.id
  }
  return active
}

export function timelineOrder<T extends { start_time: number; sort_order: number }>(segments: T[]): T[] {
  return [...segments].sort((a, b) => a.start_time - b.start_time || a.sort_order - b.sort_order)
}

/** Geometry for a timeline block, expressed in percentages of the total duration. */
export function blockGeometry(start: number, end: number, total: number): { left: string; width: string } {
  if (!Number.isFinite(total) || total <= 0) return { left: '0%', width: '0%' }
  const safeStart = Math.max(0, Math.min(start, total))
  const safeEnd = Math.max(safeStart, Math.min(end, total))
  const left = (safeStart / total) * 100
  const width = Math.max(1.2, ((safeEnd - safeStart) / total) * 100)
  return { left: `${left}%`, width: `${Math.min(width, 100 - left)}%` }
}

/** Position for reordering: move an item up/down without mutating the source array. */
export function moveItem<T>(items: T[], index: number, direction: -1 | 1): T[] {
  const target = index + direction
  if (index < 0 || index >= items.length || target < 0 || target >= items.length) return [...items]
  const copy = [...items]
  ;[copy[index], copy[target]] = [copy[target], copy[index]]
  return copy
}
