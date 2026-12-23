import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, fireEvent } from '@testing-library/vue'
import { flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import AgentTokensView from '../AgentTokensView.vue'
import { api } from '@/services/api'

vi.mock('@/services/api', () => ({
  api: {
    getAgentTokens: vi.fn(),
    getInvestigations: vi.fn(),
    revokeAgentToken: vi.fn(),
  },
}))

const TOKEN = { id: 't1', name: 'Claude Code', scope: 'user', kind: 'manual', active: true, expires_at: '2099-01-01T00:00:00Z', last_used_at: null }
const OAUTH = { ...TOKEN, id: 't2', name: 'Claude', kind: 'oauth' }

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  window.__GRAPH_LAGOON_CONFIG__ = { agents_enabled: true } as any
  vi.mocked(api.getAgentTokens).mockResolvedValue([TOKEN, OAUTH] as any)
  vi.mocked(api.getInvestigations).mockResolvedValue([])
  vi.mocked(api.revokeAgentToken).mockResolvedValue(undefined as any)
})

afterEach(() => {
  delete (window as any).__GRAPH_LAGOON_CONFIG__
  vi.restoreAllMocks()
})

describe('AgentTokensView revoke', () => {
  it('asks first: cancelling keeps the token active', async () => {
    const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false) // confirmAction's fallback without the dialog host
    const { getByTestId } = render(AgentTokensView)
    await flushPromises()
    await fireEvent.click(getByTestId('token-revoke-t1'))
    await flushPromises()
    expect(ask.mock.calls[0][0]).toContain('Revoke “Claude Code”?')
    expect(ask.mock.calls[0][0]).toContain('cannot be turned back on')
    expect(api.revokeAgentToken).not.toHaveBeenCalled()
    expect(getByTestId('token-t1')).toBeTruthy()
  })

  it('accepting revokes it and takes it off the list; an OAuth connection says it must be approved again', async () => {
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const { getByTestId, queryByTestId } = render(AgentTokensView)
    await flushPromises()
    await fireEvent.click(getByTestId('token-revoke-t2'))
    await flushPromises()
    expect(ask.mock.calls[0][0]).toContain('you approve it again')
    expect(api.revokeAgentToken).toHaveBeenCalledWith('t2')
    expect(queryByTestId('token-t2')).toBeNull()
  })
})

describe('AgentTokensView names', () => {
  it('warns when an active agent has the name, and shows the program behind a named connection', async () => {
    vi.mocked(api.getAgentTokens).mockResolvedValue([TOKEN, { ...OAUTH, name: 'reviewer', program: 'Claude Code' }] as any)
    const { getByTestId, queryByTestId } = render(AgentTokensView)
    await flushPromises()
    expect(getByTestId('token-name-taken')).toBeTruthy() // the form starts as "Claude Code"
    await fireEvent.update(getByTestId('token-name'), 'extractor')
    expect(queryByTestId('token-name-taken')).toBeNull()
    expect(getByTestId('token-oauth-t2').textContent).toBe('via OAuth · Claude Code')
  })
})
