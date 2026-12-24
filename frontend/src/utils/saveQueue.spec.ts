import { describe, expect, it } from 'vitest'
import { enqueueSave, waitForSaves } from './saveQueue'

const delay = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

describe('save queue', () => {
  it('runs saves serially even when the first one is slow', async () => {
    const order: string[] = []
    const first = enqueueSave(async () => {
      await delay(25)
      order.push('first')
      return 1
    })
    const second = enqueueSave(async () => {
      order.push('second')
      return 2
    })
    expect(await Promise.all([first, second])).toEqual([1, 2])
    expect(order).toEqual(['first', 'second'])
  })

  it('continues processing after a failed save', async () => {
    const failed = enqueueSave(async () => {
      throw new Error('save failed')
    })
    const ok = enqueueSave(async () => 'ok')
    await expect(failed).rejects.toThrow('save failed')
    await expect(ok).resolves.toBe('ok')
  })

  it('waitForSaves resolves after all pending writes settle', async () => {
    let finished = false
    void enqueueSave(async () => {
      await delay(15)
      finished = true
    })
    await waitForSaves()
    expect(finished).toBe(true)
  })
})
