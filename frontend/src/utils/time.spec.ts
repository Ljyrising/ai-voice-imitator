import { describe, expect, it } from 'vitest'
import { clamp, formatBytes, formatClock, formatSeconds, formatTime, parseTime } from './time'

describe('formatTime', () => {
  it('formats milliseconds with three decimals', () => {
    expect(formatTime(0)).toBe('00:00.000')
    expect(formatTime(1.5)).toBe('00:01.500')
    expect(formatTime(61.234)).toBe('01:01.234')
    expect(formatTime(3599.999)).toBe('59:59.999')
  })

  it('carries over when rounding pushes fraction to 1.000', () => {
    expect(formatTime(59.9999)).toBe('01:00.000')
    expect(formatTime(0.9996)).toBe('00:01.000')
  })

  it('handles invalid and negative input', () => {
    expect(formatTime(Number.NaN)).toBe('00:00.000')
    expect(formatTime(-3)).toBe('00:00.000')
    expect(formatTime(Number.POSITIVE_INFINITY)).toBe('00:00.000')
  })

  it('supports custom decimals', () => {
    expect(formatTime(12.3456, 2)).toBe('00:12.35')
    expect(formatTime(12.6, 0)).toBe('00:13')
  })
})

describe('parseTime', () => {
  it('parses mm:ss.SSS and hh:mm:ss.SSS', () => {
    expect(parseTime('00:02.000')).toBe(2)
    expect(parseTime('01:02.345')).toBe(62.345)
    expect(parseTime('01:02:03.500')).toBe(3723.5)
  })

  it('accepts plain seconds and full-width colon', () => {
    expect(parseTime('3.25')).toBe(3.25)
    expect(parseTime('0')).toBe(0)
    expect(parseTime('00：02.5')).toBe(2.5)
  })

  it('rejects seconds >= 60, negatives and garbage', () => {
    expect(parseTime('00:60.000')).toBeNull()
    expect(parseTime('00:61')).toBeNull()
    expect(parseTime('-1')).toBeNull()
    expect(parseTime('abc')).toBeNull()
    expect(parseTime('')).toBeNull()
    expect(parseTime('1:2:3:4')).toBeNull()
  })

  it('round-trips formatted values', () => {
    for (const seconds of [0, 0.25, 2.0, 5.0, 12.345, 61.234]) {
      expect(parseTime(formatTime(seconds))).toBe(seconds)
    }
  })
})

describe('formatClock and helpers', () => {
  it('formats compact clock positions', () => {
    expect(formatClock(0)).toBe('00:00')
    expect(formatClock(59.99)).toBe('00:59')
    expect(formatClock(60)).toBe('01:00')
    expect(formatClock(3661)).toBe('01:01:01')
    expect(formatClock(-1)).toBe('00:00')
  })

  it('formats seconds, bytes and clamps', () => {
    expect(formatSeconds(1.234)).toBe('1.23s')
    expect(formatSeconds(null)).toBe('—')
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(2048)).toBe('2.0 KB')
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.00 MB')
    expect(clamp(5, 0, 3)).toBe(3)
    expect(clamp(-1, 0, 3)).toBe(0)
  })
})
