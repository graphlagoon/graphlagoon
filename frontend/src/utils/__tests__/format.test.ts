import { describe, it, expect } from 'vitest'
import { formatDate, formatRelative, plural } from '@/utils/format'

describe('format', () => {
  it('formatDate gives yyyy-mm-dd HH:mm in local time, or the date alone (read the same everywhere)', () => {
    const d = new Date(2026, 9, 9, 15, 4)
    expect(formatDate(d)).toBe('2026-10-09 15:04')
    expect(formatDate(d.toISOString())).toBe('2026-10-09 15:04')
    expect(formatDate(d.getTime(), { time: false })).toBe('2026-10-09')
    expect(formatDate(null)).toBe('')
    expect(formatDate('not a date')).toBe('')
  })

  it('formatRelative says just now / N min ago / N h ago / N d ago and falls back to the date', () => {
    const now = new Date(2026, 9, 9, 15, 0)
    const ago = (ms: number) => new Date(now.getTime() - ms)
    expect(formatRelative(ago(10_000), now)).toBe('just now')
    expect(formatRelative(ago(5 * 60_000), now)).toBe('5 min ago')
    expect(formatRelative(ago(2 * 3_600_000), now)).toBe('2 h ago')
    expect(formatRelative(ago(3 * 86_400_000), now)).toBe('3 d ago')
    expect(formatRelative(ago(40 * 86_400_000), now)).toBe('2026-08-30')
    expect(formatRelative(new Date(now.getTime() + 60_000), now)).toBe('2026-10-09 15:01')
    expect(formatRelative(undefined, now)).toBe('')
  })

  it('plural puts the count first', () => {
    expect(plural(1, 'item', 'items')).toBe('1 item')
    expect(plural(3, 'item', 'items')).toBe('3 items')
    expect(plural(0, 'suggestion')).toBe('0 suggestions')
  })
})
