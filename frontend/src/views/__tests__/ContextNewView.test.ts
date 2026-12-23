/** Creating a context: the graph is seen before it is saved, and only what is needed is asked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ContextNewView from '@/views/ContextNewView.vue'
import { createGraphContext, createRestConnectionConfig } from '@/__tests__/fixtures/contexts'
import type { GraphPreview } from '@/types/contextSources'

vi.mock('@/services/api', () => ({
  api: {
    getDatasets: vi.fn(), previewGraph: vi.fn(), getTableSchema: vi.fn(), discoverSchema: vi.fn(), createGraphContext: vi.fn(),
  },
}))
import { api } from '@/services/api'

const end = (id: string, found = true) => ({ id, name: `Name ${id}`, type: found ? 'Person' : null, found })
const PREVIEW: GraphPreview = {
  edge_columns: ['payer_id', 'payer_name', 'payee_id', 'kind', 'amount'],
  node_columns: ['party_id', 'party_kind', 'name'],
  edge_structure: { src_col: 'payer_id', dst_col: 'payee_id', edge_id_col: '', relationship_type_col: 'kind' },
  node_structure: { node_id_col: 'party_id', node_type_col: 'party_kind' },
  match: { payer_id: 1, payee_id: 0.998 },
  suggestions: [],
  edges: [{ src: end('p1'), dst: end('p2'), type: 'PIX' }],
  sampled: { edges: 300, nodes: 300 },
  node_id_unique: true,
  node_types: ['Person'],
  relationship_types: ['PIX'],
}
const columns = (...names: string[]) => ({ columns: names.map((name) => ({ name, data_type: 'string', nullable: true })) }) as any

async function open(query = '') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/contexts', name: 'contexts', component: { template: '<i/>' } },
      { path: '/contexts/new', name: 'context-new', component: ContextNewView },
      { path: '/contexts/:id', name: 'context', component: { template: '<i/>' } },
    ],
  })
  await router.push(`/contexts/new${query}`)
  render(ContextNewView, { global: { plugins: [router] } })
  await waitFor(() => expect(api.getDatasets).toHaveBeenCalled())
  await new Promise((r) => setTimeout(r))
  return router
}
const pick = (role: 'edge' | 'node', table: string) => fireEvent.click(document.querySelector(`[data-testid="assign-${role}-${table}"]`)!)

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  ;(window as any).__GRAPH_LAGOON_CONFIG__ = { datasources: { sql_warehouse: true } }
  vi.mocked(api.getDatasets).mockResolvedValue({ edge_tables: ['main.pay.edges'], node_tables: ['main.pay.nodes'] } as any)
  vi.mocked(api.previewGraph).mockResolvedValue(PREVIEW)
  vi.mocked(api.getTableSchema).mockImplementation(async (table) => (table === 'edges' ? columns(...PREVIEW.edge_columns) : columns(...PREVIEW.node_columns)))
  vi.mocked(api.discoverSchema).mockResolvedValue({ node_types: ['Company', 'Person'], relationship_types: ['CARD', 'PIX'] })
  vi.mocked(api.createGraphContext).mockResolvedValue(createGraphContext({ id: 'new-1' }))
})
afterEach(() => { delete (window as any).__GRAPH_LAGOON_CONFIG__ })

describe('over warehouse tables', () => {
  it('shows real edges as soon as both tables are chosen, then creates with the columns read', async () => {
    const router = await open()
    expect(screen.queryByTestId('datasource-picker')).toBeNull() // one place only: nothing to choose
    await pick('edge', 'main.pay.edges')
    expect(api.previewGraph).not.toHaveBeenCalled()
    await pick('node', 'main.pay.nodes')
    expect((await screen.findByTestId('preview-edges')).textContent).toContain('Name p1')
    expect(api.previewGraph).toHaveBeenCalledWith('main.pay.edges', 'main.pay.nodes', {})
    // 99.8 % is said as 99, never rounded up to a perfect 100.
    expect(screen.getByTestId('note-dst_col').textContent).toContain('99% are nodes')

    const submit = screen.getByTestId('create-context-submit') as HTMLButtonElement
    expect(submit.disabled).toBe(true)
    expect(screen.getByTestId('create-blocked').textContent).toBe('Give it a name')
    await fireEvent.update(screen.getByTestId('context-name'), ' Payments ')
    await fireEvent.click(submit)
    await waitFor(() => expect(router.currentRoute.value.path).toBe('/contexts/new-1'))
    expect(vi.mocked(api.createGraphContext).mock.calls[0][0]).toEqual({
      title: 'Payments', description: undefined, datasource_type: 'sql_warehouse',
      edge_table_name: 'main.pay.edges', node_table_name: 'main.pay.nodes',
      edge_structure: { edge_id_col: '', src_col: 'payer_id', dst_col: 'payee_id', relationship_type_col: 'kind' },
      node_structure: { node_id_col: 'party_id', node_type_col: 'party_kind' },
      edge_properties: [{ name: 'payer_name', data_type: 'string' }, { name: 'amount', data_type: 'string' }],
      node_properties: [{ name: 'name', data_type: 'string' }],
      // Of the whole table, not only the sample.
      node_types: ['Company', 'Person'], relationship_types: ['CARD', 'PIX'],
    })
  })

  it('says when an end is not a node and offers the column that is', async () => {
    await open('?edge_table=main.pay.edges&node_table=main.pay.nodes')
    await screen.findByTestId('preview-edges')
    vi.mocked(api.previewGraph).mockResolvedValue({
      ...PREVIEW,
      edge_structure: { ...PREVIEW.edge_structure, src_col: 'payer_name' },
      match: { payer_name: 0, payer_id: 1, payee_id: 1 },
      suggestions: [{ field: 'src_col', column: 'payer_id', match: 1 }],
      edges: [{ src: end('Ana', false), dst: end('p2'), type: 'PIX' }],
    })
    await fireEvent.update(screen.getByTestId('col-src_col'), 'payer_name')
    expect(api.previewGraph).toHaveBeenLastCalledWith('main.pay.edges', 'main.pay.nodes', { src_col: 'payer_name' })
    await waitFor(() => expect(screen.getByTestId('note-src_col').textContent).toContain('none are nodes'))
    expect(screen.getByTestId('preview-edges').textContent).toContain('not a node')
    await fireEvent.click(screen.getByTestId('use-src_col'))
    expect(api.previewGraph).toHaveBeenLastCalledWith('main.pay.edges', 'main.pay.nodes', { src_col: 'payer_id' })
  })

  it('swaps the direction, and only the last look counts', async () => {
    await open('?edge_table=main.pay.edges&node_table=main.pay.nodes')
    await screen.findByTestId('preview-edges')
    let first!: (p: GraphPreview) => void
    vi.mocked(api.previewGraph).mockImplementationOnce(() => new Promise((r) => { first = r }))
    await fireEvent.click(screen.getByTestId('preview-swap'))
    expect(api.previewGraph).toHaveBeenLastCalledWith('main.pay.edges', 'main.pay.nodes', { src_col: 'payee_id', dst_col: 'payer_id' })
    vi.mocked(api.previewGraph).mockRejectedValueOnce(new Error('x')) // the tables changed meanwhile, and could not be read
    await fireEvent.click(screen.getByTestId('no-node-table-checkbox'))
    await screen.findByTestId('preview-error')
    first(PREVIEW)
    await new Promise((r) => setTimeout(r))
    expect(screen.queryByTestId('preview-edges')).toBeNull()
    expect(screen.getByTestId('preview-error')).toBeTruthy()
  })

  it('a triple store sends no node table, and the server names the derived columns', async () => {
    vi.mocked(api.getDatasets).mockResolvedValue({ edge_tables: ['main.pay.edges'], node_tables: [], tables: ['main.pay.edges'] } as any)
    vi.mocked(api.previewGraph).mockResolvedValue({ ...PREVIEW, node_columns: [], node_structure: null, match: {} })
    await open()
    expect((screen.getByTestId('no-node-table-checkbox') as HTMLInputElement).checked).toBe(true)
    await pick('edge', 'main.pay.edges')
    await screen.findByTestId('preview-edges')
    expect(api.previewGraph).toHaveBeenCalledWith('main.pay.edges', null, {})
    expect(screen.queryByTestId('col-node_id_col')).toBeNull()
    await fireEvent.update(screen.getByTestId('context-name'), 'Triples')
    await fireEvent.click(screen.getByTestId('create-context-submit'))
    await waitFor(() => expect(api.createGraphContext).toHaveBeenCalled())
    const sent = vi.mocked(api.createGraphContext).mock.calls[0][0]
    expect(sent).not.toHaveProperty('node_table_name')
    expect(sent).not.toHaveProperty('node_types')
    expect(sent.node_structure).toEqual({ node_id_col: 'node_id', node_type_col: 'node_type' })
  })

  it('keeps the types of the sample when the whole table cannot be read, and shows a refusal', async () => {
    vi.mocked(api.discoverSchema).mockRejectedValue(new Error('timeout'))
    vi.mocked(api.createGraphContext).mockRejectedValue({ response: { data: { detail: { error: { message: 'Column kind not found' } } } } })
    await open('?edge_table=main.pay.edges&node_table=main.pay.nodes')
    await screen.findByTestId('preview-edges')
    await fireEvent.update(screen.getByTestId('context-name'), 'P')
    await fireEvent.click(screen.getByTestId('create-context-submit'))
    expect((await screen.findByTestId('create-error')).textContent).toContain('Column kind not found')
    expect(vi.mocked(api.createGraphContext).mock.calls[0][0].node_types).toEqual(['Person'])
    expect((screen.getByTestId('context-name') as HTMLInputElement).value).toBe('P')
  })
})

describe('with no tables', () => {
  it('a graph database asks for a name only, and reads its own types', async () => {
    ;(window as any).__GRAPH_LAGOON_CONFIG__ = { datasources: { sql_warehouse: true, neptune: true } }
    await open()
    await fireEvent.click(screen.getByTestId('datasource-option-neptune'))
    expect(screen.queryByTestId('warehouse-table-picker')).toBeNull()
    await fireEvent.update(screen.getByTestId('context-name'), 'Fraud')
    await fireEvent.click(screen.getByTestId('create-context-submit'))
    await waitFor(() => expect(api.createGraphContext).toHaveBeenCalled())
    expect(api.discoverSchema).toHaveBeenCalledWith({ datasource_type: 'neptune' })
    const sent = vi.mocked(api.createGraphContext).mock.calls[0][0]
    expect(sent).toMatchObject({ title: 'Fraud', datasource_type: 'neptune', node_types: ['Company', 'Person'] })
    expect(sent).not.toHaveProperty('edge_table_name')
    expect(sent).not.toHaveProperty('edge_structure')
  })

  it('a REST connection is sent by name; without discovery nothing is asked of it', async () => {
    ;(window as any).__GRAPH_LAGOON_CONFIG__ = {
      datasources: { sql_warehouse: true },
      datasource_connections: [createRestConnectionConfig({ capabilities: { expand: false, subgraph: false, fetch_nodes: false, schema_discovery: false } })],
    }
    await open()
    await fireEvent.click(screen.getByTestId('datasource-option-rest:fraud-api'))
    await fireEvent.update(screen.getByTestId('context-name'), 'Rest')
    await fireEvent.click(screen.getByTestId('create-context-submit'))
    await waitFor(() => expect(api.createGraphContext).toHaveBeenCalled())
    expect(api.discoverSchema).not.toHaveBeenCalled()
    expect(vi.mocked(api.createGraphContext).mock.calls[0][0]).toMatchObject({ datasource_type: 'rest', datasource_name: 'fraud-api' })
  })
})

it('without the permission there is no form, only who to ask', async () => {
  ;(window as any).__GRAPH_LAGOON_CONFIG__ = { datasources: { sql_warehouse: true }, permissions: [] }
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:x*', name: 'contexts', component: { template: '<i/>' } }] })
  render(ContextNewView, { global: { plugins: [router] } })
  expect(screen.getByTestId('context-new-denied')).toBeTruthy()
  expect(screen.queryByTestId('context-name')).toBeNull()
  expect(api.getDatasets).not.toHaveBeenCalled()
})
