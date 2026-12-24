/** The sources of a context: adding one by what it answers, trying it, and what the page says of each. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/vue'
import { createPinia, setActivePinia } from 'pinia'
import ContextAgents from '@/components/context/ContextAgents.vue'
import ContextSources from '@/components/context/ContextSources.vue'
import { createGraphContext } from '@/__tests__/fixtures/contexts'
import { useContextsStore } from '@/stores/contexts'
import type { CatalogSource } from '@/types/contextSources'
import type { EnrichmentTable, GraphContext } from '@/types/graph'
import { attention, freeName, requestForDeveloper, sourceText, stateLabel, whatItDoes } from '@/utils/contextSources'
import { enrichmentFromRow, rowFromEnrichment } from '@/utils/enrichmentRow'

vi.mock('@/services/api', () => ({
  api: { getGraphContext: vi.fn(), updateGraphContext: vi.fn(), trySource: vi.fn(), previewGraph: vi.fn(), searchContexts: vi.fn() },
}))
import { api } from '@/services/api'

const DECLINES = {
  name: 'declines', label: 'Card declines', description: 'The last failed payments of one party', targets: ['node'], about: 'party',
  origin: { kind: 'topic', label: 'topic card.declines.v1, through a table' }, columns: ['at', 'reason'],
  params: [
    { name: 'party', type: 'str', required: true, default: null, description: 'Party id', choices: null, min: null, max: null },
    { name: 'days', type: 'int', required: false, default: 30, description: 'Days back', choices: null, min: 1, max: 90 },
  ],
}
const KYC = {
  name: 'kyc', label: 'KYC', description: 'Risk tier', targets: ['nodes'], columns: ['tier'],
  params: [{ name: 'scheme', type: 'str', required: true, default: null, description: '', choices: ['3', '5'], min: null, max: null }],
}
const ENTRY: EnrichmentTable = { name: 'card_declines', label: 'Card declines', table_provider: { name: 'declines', runtime_params: ['party', 'days'] } }
const told = (over: Partial<CatalogSource> = {}): CatalogSource => ({
  name: 'card_declines', label: 'Card declines', description: 'The last failed payments of one party', table: null,
  origin: { kind: 'topic', label: 'topic card.declines.v1' }, how: ['table'], lookup: null, run: null,
  table_source: { about: 'party', targets: ['node'], columns: [] }, ask_with: { tool: 'query_source', args: {} }, state: 'not_asked', ...over,
})

let stored: GraphContext
/** The server: keeps the list it is given. */
function serve(over: Partial<GraphContext> = {}) {
  stored = createGraphContext({ id: 'ctx', has_write_access: true, enrichment_tables: [], ...over })
  vi.mocked(api.getGraphContext).mockImplementation(async () => stored)
  vi.mocked(api.updateGraphContext).mockImplementation(async (_id, data) => (stored = { ...stored, ...data } as GraphContext))
}
const show = (sources: CatalogSource[] = [], props = {}) =>
  render(ContextSources, { props: { context: stored, catalog: { tables: [], sources }, ...props } })
const saved = () => vi.mocked(api.updateGraphContext).mock.calls[0][1].enrichment_tables

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  ;(window as any).__GRAPH_LAGOON_CONFIG__ = { table_providers: [DECLINES], enrichment_providers: [KYC], enrichment_sources: ['main.risk'] }
  serve()
})
afterEach(() => { delete (window as any).__GRAPH_LAGOON_CONFIG__; vi.restoreAllMocks() })

describe('adding a source', () => {
  it('is found by what it answers, tried as it is, then added to the list the server has now', async () => {
    show()
    expect(screen.getByTestId('sources-empty')).toBeTruthy()
    await fireEvent.click(screen.getByTestId('source-add'))
    await fireEvent.update(screen.getByTestId('source-question'), 'failed payments')
    expect(screen.queryByTestId('source-pick-kyc')).toBeNull()
    await fireEvent.click(screen.getByTestId('source-pick-declines'))

    vi.mocked(api.trySource).mockResolvedValue({ status: 'succeeded', problems: {}, columns: ['at', 'reason'], rows: [['today', 'no funds']], truncated: false, error: null, duration_ms: 12, data_until: '2026-12-23T11:05:00+00:00' })
    // The id of the item stands for the parameter it goes into: it is not asked twice.
    expect(screen.queryByTestId('source-try-param-party')).toBeNull()
    await fireEvent.update(screen.getByTestId('source-try-id'), '4471')
    await fireEvent.update(screen.getByTestId('source-try-param-days'), '7')
    await fireEvent.click(screen.getByTestId('source-try-ask'))
    expect((await screen.findByTestId('source-try-result')).textContent).toMatch(/no funds/)
    expect(screen.getByTestId('source-try-result').textContent).toContain('data until 2026-12-23')
    const [, entry, given, target] = vi.mocked(api.trySource).mock.calls[0]
    expect(entry).toMatchObject({ name: 'card_declines', table_provider: { name: 'declines', runtime_params: ['party', 'days'] } })
    expect([given, target]).toEqual([{ days: '7' }, { type: 'node', id: '4471' }])
    // The call an agent would make, with numbers as numbers.
    expect(screen.getByTestId('source-try-call').textContent).toContain('params = {"days":7,"party":"4471"}')

    // Someone added a source meanwhile: it is kept, and the new one takes a free name.
    stored = { ...stored, enrichment_tables: [{ ...ENTRY, label: 'Theirs' }] }
    await fireEvent.click(screen.getByTestId('source-save'))
    await waitFor(() => expect(api.updateGraphContext).toHaveBeenCalled())
    expect(saved()!.map((t) => [t.name, t.label])).toEqual([['card_declines', 'Theirs'], ['card_declines_2', 'Card declines']])
    expect(Object.keys(vi.mocked(api.updateGraphContext).mock.calls[0][1])).toEqual(['enrichment_tables'])
  })

  it('a value nobody may change must be given first', async () => {
    show()
    await fireEvent.click(screen.getByTestId('source-add'))
    await fireEvent.click(screen.getByTestId('source-pick-kyc'))
    const save = screen.getByTestId('source-save') as HTMLButtonElement
    expect(save.disabled).toBe(true)
    expect(screen.getByTestId('enrichment-provider-param-problem').textContent).toContain('needs a value')
    await fireEvent.update(screen.getByTestId('enrichment-provider-param-scheme'), '5')
    await fireEvent.click(save)
    await waitFor(() => expect(api.updateGraphContext).toHaveBeenCalled())
    // Added by hand, it does not start running after everybody's queries.
    expect(saved()).toEqual([{ name: 'kyc', label: 'KYC', provider: { name: 'kyc', target: 'nodes', run: 'manual', overwrite: false, node_props: false, params: { scheme: '5' } } }])
  })

  it('writes a lookup or a query over a table, and warns about one that is not allowed', async () => {
    show()
    await fireEvent.click(screen.getByTestId('source-add'))
    await fireEvent.click(screen.getByTestId('source-write-lookup'))
    await fireEvent.update(screen.getByTestId('enrichment-label'), 'Dispositivos de login')
    await fireEvent.update(screen.getByTestId('enrichment-table'), 'main.hr.salaries')
    expect(screen.getByTestId('enrichment-outside-sources').textContent).toContain('main.risk')
    await fireEvent.update(screen.getByTestId('enrichment-table'), 'main.risk.devices')
    expect(screen.queryByTestId('enrichment-outside-sources')).toBeNull()
    await fireEvent.update(screen.getByTestId('enrichment-key'), 'account_id')
    await fireEvent.update(screen.getByTestId('enrichment-node-types'), 'Conta')
    expect((screen.getByTestId('source-save') as HTMLButtonElement).disabled).toBe(true)
    await fireEvent.update(screen.getByTestId('enrichment-columns'), 'device_id, ip')
    await fireEvent.click(screen.getByTestId('source-save'))
    await waitFor(() => expect(api.updateGraphContext).toHaveBeenCalled())
    expect(saved()).toEqual([{
      name: 'dispositivos_de_login', label: 'Dispositivos de login', table: 'main.risk.devices', key_column: 'account_id',
      match_node_types: ['Conta'], match_source: 'node_id', cardinality: 'one', columns: ['device_id', 'ip'], promote: null,
    }])
  })

  it('a refusal keeps what was typed and says why', async () => {
    vi.mocked(api.updateGraphContext).mockRejectedValue({ response: { data: { detail: { error: { message: 'Not available to this context' } } } } })
    show()
    await fireEvent.click(screen.getByTestId('source-add'))
    await fireEvent.click(screen.getByTestId('source-pick-declines'))
    await fireEvent.update(screen.getByTestId('enrichment-description'), 'Ask it often')
    await fireEvent.click(screen.getByTestId('source-save'))
    expect((await screen.findByTestId('source-error')).textContent).toContain('Not available to this context')
    expect((screen.getByTestId('enrichment-description') as HTMLTextAreaElement).value).toBe('Ask it often')
  })

  it('an AI can write it: the prompt opens from adding, and its YAML is pasted under it and saved', async () => {
    show()
    await fireEvent.click(screen.getByTestId('source-add'))
    await fireEvent.click(screen.getByTestId('source-ask-ai'))
    const prompt = document.body.querySelector('[data-testid="enrichment-skill-text"]')!.textContent!
    // It knows what is registered, where it reads, which parameter is the item, and how agents search.
    for (const said of ['`declines`', 'Reads from: topic card.declines.v1', '`party` takes the id', 'use the words people would use', 'Sources → Import YAML']) expect(prompt).toContain(said)
    expect(prompt).not.toContain('context form')
    await fireEvent.click(document.body.querySelector('.close-btn')!)
    await fireEvent.update(screen.getByTestId('enrichment-import-text'), 'enrichment_tables:\n  - {name: d, label: Declines, table_provider: {name: declines, runtime_params: [party]}}')
    await fireEvent.click(screen.getByTestId('enrichment-import-apply'))
    await waitFor(() => expect(api.updateGraphContext).toHaveBeenCalled())
    expect(saved()![0]).toMatchObject({ name: 'd', table_provider: { name: 'declines', runtime_params: ['party'] } })
  })

  it('when nothing is registered it says who can, and what to send them', async () => {
    ;(window as any).__GRAPH_LAGOON_CONFIG__ = {}
    show()
    await fireEvent.click(screen.getByTestId('source-add'))
    expect(screen.getByTestId('source-none-registered')).toBeTruthy()
    await fireEvent.update(screen.getByTestId('source-question'), 'open tickets')
    await fireEvent.click(screen.getByTestId('source-request'))
    expect(screen.getByTestId('source-request-text').textContent).toContain('What we want to ask: open tickets')
  })
})

describe('the list', () => {
  const failed = told({ state: 'last_failed', last_failure_at: new Date(Date.now() - 3600_000).toISOString(), last_failure: 'TABLE_PROVIDER_TIMEOUT' })

  it('says what each does, where it reads, how it is doing; a try refreshes that', async () => {
    serve({ enrichment_tables: [ENTRY, { name: 'tx', label: 'Tx', table: 'main.risk.tx' }] })
    const { emitted } = show([failed])
    const row = screen.getByTestId('source-card_declines')
    expect(row.textContent).toContain('Answers with a table')
    expect(row.textContent).toContain('From topic card.declines.v1')
    expect(row.textContent).toContain('It took too long to answer.')
    // One that only lets SQL read its table is not a source: it is among the tables.
    expect(screen.queryByTestId('source-tx')).toBeNull()
    expect(screen.getByTestId('context-tables').textContent).toContain('main.risk.tx')

    vi.mocked(api.trySource).mockResolvedValue({ status: 'failed', problems: {}, columns: [], rows: [], truncated: false, error: { code: 'X', message: 'The ledger is down' }, duration_ms: 5, data_until: null })
    await fireEvent.click(screen.getByTestId('source-try-card_declines'))
    await fireEvent.update(screen.getByTestId('source-try-id'), '1')
    await fireEvent.click(screen.getByTestId('source-try-ask'))
    expect((await screen.findByTestId('source-try-result')).textContent).toContain('The ledger is down')
    expect(vi.mocked(api.trySource).mock.calls[0][1]).toBe('card_declines') // by name: what the context has
    expect(emitted().asked).toHaveLength(1)
  })

  it('removing one names the actions that stop, and a table a query still reads stays', async () => {
    const query = { name: 'risk', label: 'Risk', table: 'main.risk.r', query: { sql: 'SELECT n.node_id FROM graph_nodes n JOIN main.risk.tx t ON t.id = n.node_id', target: 'nodes' as const, run: 'auto' as const, overwrite: false, node_props: false } }
    serve({
      enrichment_tables: [ENTRY, { name: 'tx', label: 'Tx', table: 'main.risk.tx' }, query],
      context_menu_actions: [{ id: 'a', kind: 'run-table-provider', label: 'Show declines', enabled: true, source: 'card_declines' } as any],
    })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    show([told()])
    await fireEvent.click(screen.getByLabelText('Remove main.risk.tx'))
    expect(confirm).not.toHaveBeenCalled()
    expect(api.updateGraphContext).not.toHaveBeenCalled()
    await fireEvent.click(screen.getByTestId('source-remove-card_declines'))
    expect(confirm.mock.calls[0][0]).toContain('Show declines')
    await waitFor(() => expect(api.updateGraphContext).toHaveBeenCalled())
    expect(saved()!.map((t) => t.name)).toEqual(['tx', 'risk'])
  })

  it('a reader may try, not change; a writer without the permission may also remove', async () => {
    serve({ enrichment_tables: [ENTRY], has_write_access: false })
    const { unmount } = show([told()])
    expect(screen.getByTestId('source-try-card_declines')).toBeTruthy()
    for (const id of ['source-add', 'source-edit-card_declines', 'source-remove-card_declines']) expect(screen.queryByTestId(id)).toBeNull()
    unmount()
    ;(window as any).__GRAPH_LAGOON_CONFIG__.permissions = []
    serve({ enrichment_tables: [ENTRY] })
    show([told()])
    expect(screen.queryByTestId('source-add')).toBeNull()
    expect(screen.queryByTestId('source-edit-card_declines')).toBeNull()
    expect(screen.getByTestId('source-remove-card_declines')).toBeTruthy()
  })

  it('editing keeps its name, which actions and agents use, and settings of a source gone from the server', async () => {
    const gone: EnrichmentTable = { name: 'old_ledger', label: 'Old', table_provider: { name: 'ledger-v1', params: { region: 'BR' }, runtime_params: ['party'] } }
    serve({ enrichment_tables: [gone] })
    show([told({ name: 'old_ledger', state: 'not_registered' })], { open: 'old_ledger' })
    expect(screen.getByTestId('enrichment-provider-missing')).toBeTruthy()
    expect((screen.getByTestId('source-save') as HTMLButtonElement).disabled).toBe(true) // nothing changed yet
    await fireEvent.update(screen.getByTestId('enrichment-label'), 'New label')
    await fireEvent.click(screen.getByTestId('source-save'))
    await waitFor(() => expect(api.updateGraphContext).toHaveBeenCalled())
    expect(saved()).toEqual([{ ...gone, label: 'New label' }])
  })

  it('imports YAML over the current list, saying what was skipped, and what failed', async () => {
    serve({ enrichment_tables: [{ name: 'kyc', label: 'KYC', table: 'main.risk.kyc' }] })
    show()
    await fireEvent.click(screen.getByTestId('sources-as-text'))
    await fireEvent.click(screen.getByTestId('enrichment-import-toggle'))
    const yaml = 'enrichment_tables:\n  - {name: kyc, label: KYC v2, table: main.risk.kyc2}\n  - {name: led, label: Led, table: main.risk.led}\n  - {label: broken, table: ledger}'
    await fireEvent.update(screen.getByTestId('enrichment-import-text'), yaml)
    vi.mocked(api.updateGraphContext).mockRejectedValueOnce(new Error('No write access'))
    await fireEvent.click(screen.getByTestId('enrichment-import-apply'))
    await waitFor(() => expect(screen.getByTestId('enrichment-import-errors').textContent).toContain('No write access'))
    expect(screen.queryByTestId('enrichment-import-done')).toBeNull()
    await fireEvent.click(screen.getByTestId('enrichment-import-apply'))
    await waitFor(() => expect(screen.getByTestId('enrichment-import-done').textContent).toContain('1 added, 1 replaced'))
    expect(screen.getByTestId('enrichment-import-errors').textContent).toContain('catalog.schema.table')
    expect(stored.enrichment_tables!.map((t) => t.label)).toEqual(['KYC v2', 'Led'])
    await fireEvent.click(screen.getByTestId('enrichment-ask-ai'))
    expect(document.body.querySelector('[data-testid="enrichment-skill-text"]')!.textContent).toContain(`Edge table \`${stored.edge_table_name}\``)
  })
})

describe('what a review found', () => {
  const edit = async () => {
    show([told()], { open: 'card_declines' })
    await fireEvent.update(screen.getByTestId('enrichment-label'), 'Mine')
  }
  it('a source changed or removed meanwhile is not overwritten nor brought back', async () => {
    serve({ enrichment_tables: [ENTRY] })
    await edit()
    stored = { ...stored, enrichment_tables: [{ ...ENTRY, description: 'Theirs' }] }
    await fireEvent.click(screen.getByTestId('source-save'))
    expect((await screen.findByTestId('source-error')).textContent).toContain('Someone changed this source')
    stored = { ...stored, enrichment_tables: [] }
    await fireEvent.click(screen.getByTestId('source-save'))
    await waitFor(() => expect(screen.getByTestId('source-error').textContent).toContain('Someone removed this source'))
    expect(api.updateGraphContext).not.toHaveBeenCalled()
  })

  it('every entry that only allows a table can be seen and changed, also one another source reads', async () => {
    serve({ enrichment_tables: [
      { name: 'dev', label: 'Devices', table: 'main.risk.d', key_column: 'id', match_node_types: ['P'], columns: ['x'] },
      { name: 'again', label: 'Again', table: 'main.risk.d' },
    ] })
    show()
    await fireEvent.click(screen.getByLabelText('Edit main.risk.d'))
    expect((screen.getByTestId('enrichment-label') as HTMLInputElement).value).toBe('Again')
  })

  it('what a source reads from can be replaced under the same name', async () => {
    ;(window as any).__GRAPH_LAGOON_CONFIG__.table_providers = [DECLINES, { ...DECLINES, name: 'declines-v2', label: 'V2', params: [DECLINES.params[0], { ...DECLINES.params[1], name: 'weeks' }] }]
    serve({ enrichment_tables: [ENTRY] })
    show([told()], { open: 'card_declines' })
    await fireEvent.update(screen.getByTestId('enrichment-provider'), 'declines-v2')
    await fireEvent.click(screen.getByTestId('source-save'))
    await waitFor(() => expect(api.updateGraphContext).toHaveBeenCalled())
    expect(saved()).toEqual([{ ...ENTRY, table_provider: { name: 'declines-v2', runtime_params: ['party', 'weeks'] } }])
  })

  it('a try follows how the source is set: a fixed item, an edge, either half of a lookup and a query', async () => {
    vi.mocked(api.trySource).mockResolvedValue({ status: 'succeeded', problems: {}, columns: [], rows: [], truncated: false, error: null, duration_ms: 1, data_until: null })
    const ask = async (name: string) => {
      await fireEvent.click(screen.getByTestId(`source-try-${name}`))
      return () => fireEvent.click(screen.getByTestId('source-try-ask'))
    }
    ;(window as any).__GRAPH_LAGOON_CONFIG__.table_providers = [DECLINES, { ...DECLINES, name: 'edge', targets: ['edge'] }]
    const query = { sql: 'SELECT edge_id FROM graph_edges', target: 'edges' as const, run: 'auto' as const, overwrite: false, node_props: false }
    serve({ enrichment_tables: [
      { ...ENTRY, name: 'fixed', table_provider: { name: 'declines', params: { party: '42' }, runtime_params: ['days'] } },
      { ...ENTRY, name: 'edgy', table_provider: { name: 'edge', runtime_params: ['party'] } },
      { name: 'both', label: 'Both', table: 'main.risk.b', key_column: 'id', match_node_types: ['P'], columns: ['x'], query },
    ] })
    show()
    let go = await ask('fixed')
    expect(screen.queryByTestId('source-try-id')).toBeNull()
    await go()
    expect(vi.mocked(api.trySource).mock.lastCall!.slice(1)).toEqual(['fixed', {}, undefined, undefined])
    go = await ask('edgy')
    await fireEvent.update(screen.getByTestId('source-try-id'), 'e1')
    await go()
    expect(vi.mocked(api.trySource).mock.lastCall!.slice(1)).toEqual(['edgy', {}, { type: 'edge', id: 'e1' }, undefined])
    go = await ask('both')
    await fireEvent.update(screen.getByTestId('source-try-id'), 'n1')
    await go()
    expect(vi.mocked(api.trySource).mock.lastCall!.slice(1)).toEqual(['both', {}, { type: 'node', id: 'n1' }, 'lookup'])
    await fireEvent.update(screen.getByTestId('source-try-how'), 'run')
    expect(screen.getByLabelText('From node')).toBeTruthy()
  })
})

describe('what agents see', () => {
  it('runs the search agents run and shows their answer; a miss says what to write', async () => {
    const { emitted } = render(ContextAgents, { props: { context: createGraphContext({ id: 'ctx', enrichment_tables: [ENTRY] }) } })
    const hit = { name: 'card_declines', label: 'Card declines', answers: 'Failed payments', returns: ['at'], origin: 'topic x', state: 'late' as const, ask_with: { tool: 'query_source', args: { name: 'card_declines' } } }
    vi.mocked(api.searchContexts).mockResolvedValueOnce({ contexts: [{ id: 'ctx', title: 'T', matched_sources: [hit] }], total: 1, partial: false })
    await fireEvent.update(screen.getByTestId('agents-search'), 'failed payments')
    await fireEvent.submit(screen.getByTestId('agents-search').closest('form')!)
    expect(JSON.parse((await screen.findByTestId('agents-answer')).textContent!)).toEqual(hit)
    expect(api.searchContexts).toHaveBeenCalledWith('failed payments', 'ctx')
    vi.mocked(api.searchContexts).mockResolvedValueOnce({ contexts: [], total: 0, partial: false })
    await fireEvent.update(screen.getByTestId('agents-search'), 'risk level')
    await fireEvent.submit(screen.getByTestId('agents-search').closest('form')!)
    await waitFor(() => expect(screen.getByTestId('agents-found').textContent).toContain('says “risk level”'))
    expect(screen.queryByTestId('agents-answer')).toBeNull()
    await fireEvent.click(screen.getByText('Go to the sources'))
    expect(emitted().sources).toHaveLength(1)
  })
})

describe('words for a source', () => {
  it('state: tells late from failing, and says nothing of one the warehouse answers', () => {
    const now = new Date('2026-12-23T15:00:00Z')
    expect(stateLabel({ state: 'answered', last_answer_at: '2026-12-23T14:55:00Z', duration_ms: 1234 }, now)).toMatchObject({ tone: 'good', detail: 'Took 1.2 s' })
    expect(stateLabel({ state: 'late', data_until: '2026-12-23T11:05:00Z' }, now)).toMatchObject({ tone: 'warn', text: 'Data is late' })
    expect(stateLabel({ state: 'last_failed', last_failure: 'TABLE_PROVIDER_FAILED' }, now)!.detail).toBe('Try it to see why.')
    expect(stateLabel({})).toBeNull()
  })

  it('attention: what is broken first, then what an agent cannot understand', () => {
    const notes = attention(createGraphContext({ description: '' }), [
      told({ name: 'a', label: 'A', state: 'late' }), told({ name: 'b', label: 'B', state: 'not_registered' }), told({ name: 'c', label: 'C', description: null }),
    ])
    expect(notes.map((n) => n.title)).toEqual(['B: not on this server', 'A: data is late', 'This context has no description', 'C has no description'])
  })

  it('names and searches a source by what it does, and by its developer’s words', () => {
    expect(whatItDoes({ name: 'x', label: 'X', table: 't', key_column: 'k', query: { sql: '', target: 'edges', run: 'auto', overwrite: false, node_props: false } })).toBe('Adds values to the edges · Looks up a node’s rows')
    expect(sourceText(ENTRY)).toContain('failed payments')
    expect(sourceText(ENTRY)).toContain('card.declines.v1')
    expect(freeName('a', ['a', 'a_2'])).toBe('a_3')
    expect(requestForDeveloper('', createGraphContext({ title: 'Pay' }))).toContain('context "Pay"')
  })

  it('a stored source survives the form unchanged', () => {
    const entries: EnrichmentTable[] = [
      ENTRY,
      { name: 'k', label: 'K', provider: { name: 'kyc', target: 'nodes', run: 'auto', overwrite: true, node_props: true, edge_props: true, params: { scheme: '3' }, runtime_params: ['scheme'] } },
      { name: 'l', label: 'L', description: 'd', table: 'a.b.c', key_column: 'id', match_node_types: ['P'], match_source: { kind: 'prop', name: 'doc' }, cardinality: 'many', columns: ['x'], promote: { node_type: 'D', id_column: 'x', edge_type: 'USED' }, query: { sql: 'SELECT 1', target: 'edges', run: 'manual', overwrite: false, node_props: false } },
    ]
    for (const e of entries) expect(enrichmentFromRow(rowFromEnrichment(e))).toEqual(e)
  })
})

it('changing the sources does not blank the page with a loading state', async () => {
  const store = useContextsStore()
  store.contexts = [stored]
  let loading = false
  vi.mocked(api.updateGraphContext).mockImplementation(async (_i, d) => { loading ||= store.loading; return { ...stored, ...d } as GraphContext })
  await store.changeSources('ctx', () => [ENTRY])
  expect(loading).toBe(false)
  expect(store.contexts[0].enrichment_tables).toEqual([ENTRY])
})
