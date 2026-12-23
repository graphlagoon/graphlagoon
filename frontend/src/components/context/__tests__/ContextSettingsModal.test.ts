import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, fireEvent } from '@testing-library/vue'
import { setActivePinia, createPinia } from 'pinia'
import { nextTick } from 'vue'
import ContextSettingsModal from '@/components/context/ContextSettingsModal.vue'
import { createGraphContext } from '@/__tests__/fixtures/contexts'

vi.mock('@/services/api', () => ({
  api: {
    discoverSchema: vi.fn(),
    updateGraphContext: vi.fn(),
    getExplorations: vi.fn(),
    listStylePresets: vi.fn(),
    getStylePreset: vi.fn(),
  },
}))

import { api } from '@/services/api'

/** Resolve pending microtasks from the component's watchers. */
async function flush() {
  for (let i = 0; i < 5; i++) await Promise.resolve()
  await nextTick()
}

function renderModal(props: Record<string, unknown>) {
  return render(ContextSettingsModal, { props: props as any })
}

function titleInput(container: Element) {
  return container.querySelector('input[placeholder="My Graph Context"]') as HTMLInputElement
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

describe('ContextSettingsModal', () => {
  describe('edit mode', () => {
    it('seeds the form from the given context', async () => {
      const context = createGraphContext({
        title: 'Existing Title',
        description: 'Existing description',
        tags: ['env:prod'],
      })

      const { container } = renderModal({ open: true, context })
      await flush()

      expect(titleInput(container).value).toBe('Existing Title')
    })

    it('renders table names as disabled text, not selects', async () => {
      const context = createGraphContext({ edge_table_name: 'db.edges', node_table_name: 'db.nodes' })
      const { container } = renderModal({ open: true, context })
      await flush()

      const selects = container.querySelectorAll('select:not([data-testid="semantics-unit"])')
      expect(selects.length).toBe(0)
      const disabledInputs = Array.from(container.querySelectorAll('input[disabled]')) as HTMLInputElement[]
      expect(disabledInputs.some((i) => i.value === 'db.edges')).toBe(true)
      expect(disabledInputs.some((i) => i.value === 'db.nodes')).toBe(true)
    })

    it('sends only the fields this form edits, never node/edge_properties', async () => {
      const context = createGraphContext({ id: 'ctx-edit' })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)

      const { getByTestId, container } = renderModal({ open: true, context })
      await flush()

      await fireEvent.update(titleInput(container), 'Renamed')
      await fireEvent.click(getByTestId('context-settings-submit'))
      await flush()

      expect(api.updateGraphContext).toHaveBeenCalledTimes(1)
      const [id, payload] = vi.mocked(api.updateGraphContext).mock.calls[0]
      expect(id).toBe('ctx-edit')
      expect(payload.title).toBe('Renamed')
      expect(payload).not.toHaveProperty('node_properties')
      expect(payload).not.toHaveProperty('edge_properties')
      expect(payload).not.toHaveProperty('edge_table_name')
      expect(payload).not.toHaveProperty('node_table_name')
    })

    it('sends the edited structural columns as plain text values', async () => {
      const context = createGraphContext({ id: 'ctx-edit' })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)

      const { getByTestId, container } = renderModal({ open: true, context })
      await flush()

      const srcInput = container.querySelector('input[placeholder="src"]') as HTMLInputElement
      await fireEvent.update(srcInput, 'source_id')
      await fireEvent.click(getByTestId('context-settings-submit'))
      await flush()

      const [, payload] = vi.mocked(api.updateGraphContext).mock.calls[0]
      expect(payload.edge_structure?.src_col).toBe('source_id')
    })

    it('offers type Discover, using the context\'s own tables and structural columns', async () => {
      const context = createGraphContext({
        edge_table_name: 'db.edges',
        node_table_name: 'db.nodes',
      })
      vi.mocked(api.discoverSchema).mockResolvedValue({
        node_types: ['Person', 'Company'],
        relationship_types: ['KNOWS'],
      })

      const { getByTestId } = renderModal({ open: true, context })
      await flush()

      await fireEvent.click(getByTestId('discover-types-btn'))
      await flush()

      expect(api.discoverSchema).toHaveBeenCalledTimes(1)
      const [request] = vi.mocked(api.discoverSchema).mock.calls[0]
      expect(request.edge_table).toBe('db.edges')
      expect(request.node_table).toBe('db.nodes')
      expect(request.columns?.node_type_col).toBe(context.node_structure.node_type_col)
    })

    it('discovered types land in the payload, and properties still do not', async () => {
      const context = createGraphContext({ id: 'ctx-edit' })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)
      vi.mocked(api.discoverSchema).mockResolvedValue({
        node_types: ['Person', 'Company', 'Shop'],
        relationship_types: ['BUYS'],
      })

      const { getByTestId } = renderModal({ open: true, context })
      await flush()

      await fireEvent.click(getByTestId('discover-types-btn'))
      await flush()
      await fireEvent.click(getByTestId('context-settings-submit'))
      await flush()

      const [, payload] = vi.mocked(api.updateGraphContext).mock.calls[0]
      expect(payload.node_types).toEqual(['Person', 'Company', 'Shop'])
      expect(payload.relationship_types).toEqual(['BUYS'])
      // Discovery must not have pulled property columns in as a side effect.
      expect(payload).not.toHaveProperty('node_properties')
      expect(payload).not.toHaveProperty('edge_properties')
    })

    it('loads identity keys and saves an added one', async () => {
      const person = {
        node_type: 'Person',
        entity: 'Customer',
        source: { kind: 'prop' as const, name: 'national_id' },
        normalize: 'digits' as const,
      }
      const context = createGraphContext({ id: 'ctx-edit', identity_keys: [person] })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)

      const { getByTestId, getAllByTestId } = renderModal({ open: true, context })
      await flush()
      expect(getByTestId('identity-key-chips').textContent).toContain('Customer')

      await fireEvent.click(getByTestId('identity-key-add'))
      await fireEvent.update(getAllByTestId('identity-key-node-type')[1], 'Account')
      await fireEvent.update(getAllByTestId('identity-key-entity')[1], 'BankAccount')
      await fireEvent.update(getAllByTestId('identity-key-normalize')[1], 'account')
      await fireEvent.click(getByTestId('context-settings-submit'))
      await flush()

      const [, payload] = vi.mocked(api.updateGraphContext).mock.calls[0]
      expect(payload.identity_keys).toEqual([
        person,
        { node_type: 'Account', entity: 'BankAccount', source: 'node_id', normalize: 'account' },
      ])
    })

    it('shows and sends one part when asked for one', async () => {
      const context = createGraphContext({ id: 'ctx-edit', description: 'Old' })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)
      const { getByTestId, queryByTestId } = renderModal({ open: true, context, section: 'about' })
      expect(queryByTestId('identity-keys-section')).toBeNull()
      expect(queryByTestId('discover-types-btn')).toBeNull()
      // An emptied description is cleared, not left as it was.
      await fireEvent.update(getByTestId('context-description'), '')
      await fireEvent.click(getByTestId('context-settings-submit'))
      await flush()
      // Only what changed: the title someone else may have just changed is not put back.
      expect(vi.mocked(api.updateGraphContext).mock.calls[0][1]).toEqual({ description: '' })
    })

    it('keeps what it has no field for, and a save that changes nothing sends nothing', async () => {
      const key = { node_type: 'Card', entity: 'Card', source: 'node_id' as const, normalize: 'regex' as const, pattern: '^([0-9]+)-' }
      const context = createGraphContext({ id: 'ctx-edit', identity_keys: [key], edge_semantics: { amount_prop: 'v', amount_unit: 'units', weight_prop: 'w', timestamp_prop: 't' } })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)
      const { getByTestId, emitted } = renderModal({ open: true, context, section: 'cases' })
      await fireEvent.click(getByTestId('context-settings-submit'))
      await flush()
      expect(api.updateGraphContext).not.toHaveBeenCalled()
      expect(emitted().close).toHaveLength(1)
      expect((getByTestId('identity-key-pattern') as HTMLInputElement).value).toBe(key.pattern)
      await fireEvent.update(getByTestId('identity-key-entity'), 'BankCard')
      await fireEvent.update(getByTestId('semantics-currency'), 'brl')
      await fireEvent.click(getByTestId('context-settings-submit'))
      await flush()
      expect(vi.mocked(api.updateGraphContext).mock.calls[0][1]).toEqual({
        identity_keys: [{ ...key, entity: 'BankCard' }],
        edge_semantics: { amount_prop: 'v', amount_unit: 'units', time_prop: null, currency: 'BRL', weight_prop: 'w', timestamp_prop: 't' },
      })
    })

    it('never sends the sources, and says why a save failed', async () => {
      const context = createGraphContext({ id: 'ctx-edit', enrichment_tables: [{ name: 'kyc', label: 'KYC', table: 'a.b.c' }] })
      vi.mocked(api.updateGraphContext).mockRejectedValue({ response: { data: { detail: { error: { message: 'Column nope not found' } } } } })
      const { getByTestId, container, emitted } = renderModal({ open: true, context })
      await fireEvent.update(titleInput(container), 'Renamed')
      await fireEvent.click(getByTestId('context-settings-submit'))
      await flush()
      expect(vi.mocked(api.updateGraphContext).mock.calls[0][1]).not.toHaveProperty('enrichment_tables')
      expect(getByTestId('context-settings-error').textContent).toContain('Column nope not found')
      expect(emitted().saved).toBeUndefined()
    })

    it('saves the edge amount and time semantics', async () => {
      const context = createGraphContext({ id: 'ctx-edit', edge_semantics: { amount_prop: 'valor', currency: 'BRL' } })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)

      const { getByTestId } = renderModal({ open: true, context })
      await flush()
      await fireEvent.update(getByTestId('semantics-unit'), 'cents')
      await fireEvent.update(getByTestId('semantics-time'), 'data')
      await fireEvent.click(getByTestId('context-settings-submit'))
      await flush()

      const [, payload] = vi.mocked(api.updateGraphContext).mock.calls[0]
      expect(payload.edge_semantics).toEqual({
        amount_prop: 'valor', amount_unit: 'cents', time_prop: 'data', currency: 'BRL',
      })
    })
  })
  describe('default look (default_behaviors.look)', () => {
    const LOOK = { nodeTypeColors: { Person: '#ff0000' }, layout_algorithm: 'circular' }

    beforeEach(() => {
      vi.mocked(api.getExplorations).mockResolvedValue([
        { id: 'exp-1', title: 'Styled', state: { ...LOOK, behaviors: { viewMode: '2d-proj' } } },
        { id: 'exp-2', title: 'Plain', state: {} },
      ] as any)
      vi.mocked(api.listStylePresets).mockResolvedValue([{ name: 'dark' }] as any)
      vi.mocked(api.getStylePreset).mockResolvedValue({ name: 'dark', settings: { nodeTypeColors: { Person: '#000' } } } as any)
    })

    async function submitted() {
      await flush()
      return vi.mocked(api.updateGraphContext).mock.calls[0][1]
    }

    it('keeps the look out of the behaviors textarea and saves both back', async () => {
      const context = createGraphContext({ id: 'ctx', default_behaviors: { viewMode: '3d', look: { ...LOOK, source: 'json' } } })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)
      const { getByTestId } = renderModal({ open: true, context })
      await flush()

      expect((getByTestId('create-context-default-behaviors') as HTMLTextAreaElement).value).not.toContain('look')
      expect(getByTestId('context-default-look-summary').textContent).toContain('1 type color')
      await fireEvent.update(getByTestId('create-context-default-behaviors'), '{"viewMode": "2d"}')
      await fireEvent.click(getByTestId('context-settings-submit'))
      expect((await submitted()).default_behaviors).toEqual({ viewMode: '2d', look: { ...LOOK, source: 'json' } })
    })

    it('imports the look of an exploration, listing only explorations that have one', async () => {
      const context = createGraphContext({ id: 'ctx' })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)
      const { getByTestId } = renderModal({ open: true, context })
      await flush()

      await fireEvent.click(getByTestId('context-default-look-open-import'))
      await flush()
      const select = getByTestId('context-default-look-source') as HTMLSelectElement
      const values = [...select.options].map((o) => o.value)
      expect(values).toContain('exploration:exp-1')
      expect(values).not.toContain('exploration:exp-2')
      expect(values).toContain('preset:dark')

      await fireEvent.update(select, 'exploration:exp-1')
      await fireEvent.click(getByTestId('context-default-look-import'))
      await flush()
      await fireEvent.click(getByTestId('context-settings-submit'))
      const payload = await submitted()
      expect(payload.default_behaviors?.look).toEqual({ ...LOOK, source: 'exploration:Styled' })
    })

    it('imports the behaviors of an exploration into the textarea', async () => {
      const context = createGraphContext({ id: 'ctx', default_behaviors: { autoLoadOnOpen: true } })
      const { getByTestId } = renderModal({ open: true, context })
      await flush()
      await fireEvent.click(getByTestId('context-default-look-open-import'))
      await flush()
      await fireEvent.update(getByTestId('context-default-look-source'), 'exploration:exp-1')
      await fireEvent.click(getByTestId('context-default-behaviors-import'))
      await flush()
      expect(JSON.parse((getByTestId('create-context-default-behaviors') as HTMLTextAreaElement).value)).toEqual({
        autoLoadOnOpen: true,
        viewMode: '2d-proj',
      })
    })

    it('imports a preset and pasted JSON; Clear removes the look', async () => {
      const context = createGraphContext({ id: 'ctx', default_behaviors: { viewMode: '3d', look: { ...LOOK, source: 'json' } } })
      vi.mocked(api.updateGraphContext).mockResolvedValue(context)
      const { getByTestId, queryByTestId } = renderModal({ open: true, context })
      await flush()

      await fireEvent.click(getByTestId('context-default-look-open-import'))
      await flush()
      await fireEvent.update(getByTestId('context-default-look-source'), 'preset:dark')
      await fireEvent.click(getByTestId('context-default-look-import'))
      await flush()
      expect(getByTestId('context-default-look-summary').textContent).toContain('preset “dark”')

      await fireEvent.click(getByTestId('context-default-look-open-import'))
      await flush()
      await fireEvent.update(getByTestId('context-default-look-source'), 'json')
      await fireEvent.update(getByTestId('context-default-look-json'), 'not json')
      await fireEvent.click(getByTestId('context-default-look-import'))
      await flush()
      expect(getByTestId('context-default-look-error').textContent).toContain('Not valid JSON')

      await fireEvent.click(queryByTestId('context-default-look-clear')!)
      await fireEvent.click(getByTestId('context-settings-submit'))
      expect((await submitted()).default_behaviors).toEqual({ viewMode: '3d' })
    })
  })
})
