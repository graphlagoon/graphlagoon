import { describe, it, expect } from 'vitest'
import { decidedByAgent, decisionAuthor } from '@/utils/decisionAuthor'

describe('decisionAuthor', () => {
  it('names the agent and the person it acted for, or the person alone', () => {
    const byAgent = { decided_by: 'ana@x.com', decided_by_agent: { name: 'Triage-bot', token_id: 't1' } }
    expect(decisionAuthor(byAgent)).toBe('agent Triage-bot for ana@x.com')
    expect(decidedByAgent(byAgent)).toBe('Triage-bot')
    expect(decisionAuthor({ decided_by: 'ana@x.com' })).toBe('ana@x.com')
    expect(decidedByAgent({ decided_by_agent: null })).toBeNull()
  })
})
