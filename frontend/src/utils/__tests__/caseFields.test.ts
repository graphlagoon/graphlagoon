import { describe, it, expect } from 'vitest'
import { fieldInput, fieldInputType, fieldText } from '@/utils/caseFields'

describe('case fields (06 §1)', () => {
  it('shows money with two decimals, numbers and text as they are, nothing as a dash', () => {
    expect(fieldText({ type: 'money' }, 84000)).toBe(new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(84000))
    expect(fieldText({ type: 'number' }, 3)).toBe('3')
    expect(fieldText({ type: 'enum' }, '5999')).toBe('5999')
    expect(fieldText({ type: 'text' }, null)).toBe('—')
  })

  it('reads an input: numbers as numbers, empty as null (removes the field)', () => {
    expect(fieldInput({ type: 'money' }, ' 1200.5 ')).toBe(1200.5)
    expect(fieldInput({ type: 'text' }, ' M-1 ')).toBe('M-1')
    expect(fieldInput({ type: 'date' }, '')).toBeNull()
  })

  it('a datetime has its own input and reads in the locale of the reader', () => {
    expect(fieldInputType({ type: 'datetime' })).toBe('datetime-local')
    expect(fieldInputType({ type: 'date' })).toBe('date')
    expect(fieldInputType({ type: 'money' })).toBe('number')
    expect(fieldText({ type: 'datetime' }, '2026-11-25T02:11:00+00:00')).toBe(new Date('2026-11-25T02:11:00+00:00').toLocaleString())
    expect(fieldText({ type: 'datetime' }, 'not a date')).toBe('not a date')
  })
})
