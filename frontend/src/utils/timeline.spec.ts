import { describe, expect, it } from 'vitest'
import { blockGeometry, findOverlapIssues, getActiveSegmentId, moveItem, timelineOrder } from './timeline'

function seg(id: string, speaker: string, start: number, end: number) {
  return { id, speaker_name: speaker, start_time: start, end_time: end }
}

describe('findOverlapIssues', () => {
  it('returns no issues for clean, contiguous or gapped timelines', () => {
    expect(findOverlapIssues([seg('a', '小明', 0, 2), seg('b', '小红', 2, 4), seg('c', '旁白', 5, 6)])).toEqual([])
  })

  it('detects overlaps regardless of input order', () => {
    const issues = findOverlapIssues([seg('b', '小红', 1.5, 4), seg('a', '小明', 0, 2)])
    expect(issues).toHaveLength(1)
    expect(issues[0]).toContain('时间重叠')
    expect(issues[0]).toContain('0.500')
  })

  it('flags end before or equal to start', () => {
    expect(findOverlapIssues([seg('a', '小明', 2, 2)])[0]).toContain('结束时间必须晚于开始时间')
    expect(findOverlapIssues([seg('a', '小明', 3, 1)])[0]).toContain('结束时间必须晚于开始时间')
  })

  it('flags negative starts and non-finite values', () => {
    expect(findOverlapIssues([seg('a', '小明', -1, 1)])[0]).toContain('不能为负数')
    expect(findOverlapIssues([seg('a', '小明', Number.NaN, 1)])[0]).toContain('不是有效数字')
  })
})

describe('getActiveSegmentId', () => {
  const intervals = [
    { id: 'b', start: 2.5, end: 4, sort_order: 2 },
    { id: 'a', start: 0, end: 2.5, sort_order: 1 },
  ]

  it('uses start inclusive and end exclusive semantics', () => {
    expect(getActiveSegmentId(intervals, 0)).toBe('a')
    expect(getActiveSegmentId(intervals, 2.499)).toBe('a')
    expect(getActiveSegmentId(intervals, 2.5)).toBe('b')
    expect(getActiveSegmentId(intervals, 4)).toBeNull()
  })

  it('returns null inside gaps or before the timeline', () => {
    expect(getActiveSegmentId(intervals, -1)).toBeNull()
    expect(getActiveSegmentId([{ id: 'x', start: 1, end: 2, sort_order: 1 }], 0.5)).toBeNull()
  })
})

describe('timelineOrder and blockGeometry', () => {
  it('sorts by start time then sort order', () => {
    const items = [
      { id: 'b', start_time: 3, sort_order: 2 },
      { id: 'a', start_time: 1, sort_order: 1 },
      { id: 'c', start_time: 3, sort_order: 1 },
    ]
    expect(timelineOrder(items).map((i) => i.id)).toEqual(['a', 'c', 'b'])
  })

  it('produces percentage geometry clamped into the timeline', () => {
    expect(blockGeometry(2, 5, 10)).toEqual({ left: '20%', width: '30%' })
    const clamped = blockGeometry(9, 12, 10)
    expect(clamped.left).toBe('90%')
    expect(parseFloat(clamped.width)).toBeCloseTo(10, 5)
    expect(parseFloat(blockGeometry(0, 0.01, 100).width)).toBeGreaterThanOrEqual(1.2)
    expect(blockGeometry(0, 1, 0)).toEqual({ left: '0%', width: '0%' })
  })
})

describe('moveItem', () => {
  it('swaps adjacent items without mutating the source', () => {
    const source = ['a', 'b', 'c']
    expect(moveItem(source, 0, 1)).toEqual(['b', 'a', 'c'])
    expect(moveItem(source, 2, -1)).toEqual(['a', 'c', 'b'])
    expect(source).toEqual(['a', 'b', 'c'])
  })

  it('returns a copy when the move is out of range', () => {
    const source = ['a', 'b']
    const result = moveItem(source, 0, -1)
    expect(result).toEqual(['a', 'b'])
    expect(result).not.toBe(source)
  })
})
