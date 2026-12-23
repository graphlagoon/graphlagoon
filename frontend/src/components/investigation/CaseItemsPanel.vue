<script setup lang="ts">
/**
 * Material of the case (05 §3, left column): the brief at the top (★, markdown),
 * then one list grouped by kind. A row shows the "on canvas" checkbox (graph
 * items), icon, title, short id, author chip, "suggested" with Confirm/Reject
 * in place, the pin badge and remove. "+ Add" opens the exploration picker;
 * "Upload" the file assistant; "Note" a markdown editor for a new document/note.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { AlertTriangle, Bot, ExternalLink, FileText, FileType, GitBranch, Globe, Image as ImageIcon, Link as LinkIcon, Lock, Pin, Plus, StickyNote, Table2, Terminal, Upload, User } from 'lucide-vue-next';
import QueryItemCard from './QueryItemCard.vue';
import TableOpsDialog, { type TableOp } from './TableOpsDialog.vue';
import { useInvestigationStore, isGraphItem } from '@/stores/investigation';
import { itemGlyph, opensInReader } from '@/utils/itemPreview';
import { isNewItem, markOpened } from '@/utils/caseVisit';
import { briefPrompt } from '@/utils/briefPrompt';
import { useItemViewerStore } from '@/stores/itemViewer';
import { useAuthStore } from '@/stores/auth';
import { usePermissions } from '@/composables/usePermissions';
import { useToast } from '@/composables/useToast';
import { confirmAction } from '@/composables/useConfirm';
import { useAddToCase } from '@/composables/useAddToCase';
import { authorText } from '@/utils/caseAuthor';
import { getErrorMessage } from '@/utils/errorMessage';
import { formatRelative } from '@/utils/format';
import { ITEM_KIND_PLURALS } from '@/utils/investigationStatus';
import { explorationUrl } from '@/utils/investigationLinks';
import { renderMarkdown } from '@/utils/markdown';
import { api } from '@/services/api';

function readFlag(key: string): boolean {
  try {
    return localStorage.getItem(key) === '1';
  } catch {
    return false;
  }
}
function writeFlag(key: string, on: boolean) {
  try {
    localStorage.setItem(key, on ? '1' : '0');
  } catch {
    /* private mode: the choice lasts the page */
  }
}
import type { CaseItem, ItemKind } from '@/types/investigation';

const props = defineProps<{ canEdit: boolean; activeItem?: string | null }>();
const emit = defineEmits<{ add: []; upload: []; select: [item: CaseItem]; collapse: [] }>();

const store = useInvestigationStore();
const viewer = useItemViewerStore();
/**
 * Picking an item shows it: a graph on the canvas, anything else in the reader that takes
 * the canvas's place (the list and the inspector stay at hand to judge it and move on).
 */
function pick(item: CaseItem) {
  markOpened(item.id);
  emit('select', item);
  if (opensInReader(item)) viewer.open(item.id);
  else viewer.close();
}
const GLYPHS = { table: Table2, query: Terminal, note: StickyNote, image: ImageIcon, pdf: FileType, page: Globe, link: LinkIcon, text: FileText };
const GLYPH_LABELS = { table: 'Table', query: 'Query', note: 'Note', image: 'Image', pdf: 'PDF', page: 'Page (HTML)', link: 'Link', text: 'Document' };
const isNew = (item: CaseItem) => isNewItem(item, store.current?.id, auth.email);
const auth = useAuthStore();
const { can } = usePermissions();
const toast = useToast();
const addToCase = useAddToCase(computed(() => store.current?.id));

// --- drop and paste (05 §3): files → documents/tables, text → note | link | table ---
const dragging = ref(false);
async function onDrop(event: DragEvent) {
  dragging.value = false;
  if (!props.canEdit) return;
  const files = [...(event.dataTransfer?.files ?? [])];
  if (files.length) {
    for (const file of files) await addToCase.addDocument(file);
    return;
  }
  const text = event.dataTransfer?.getData('text/plain');
  if (text?.trim()) await addToCase.addPasted(text);
}
async function onPaste(event: ClipboardEvent) {
  const target = event.target as HTMLElement | null;
  if (!props.canEdit || target?.closest('input, textarea, [contenteditable]')) return;
  const files = [...(event.clipboardData?.files ?? [])];
  const text = event.clipboardData?.getData('text/plain') ?? '';
  if (!files.length && !text.trim()) return;
  event.preventDefault();
  for (const file of files) await addToCase.addDocument(file);
  if (!files.length) await addToCase.addPasted(text);
}

// --- operations between tables (05 §3): multi-select → Join | Compare | Promote | Merge ---
const selectedTables = ref<Set<string>>(new Set());
const tableOp = ref<TableOp | null>(null);
const opItems = computed(() => store.items.filter((i) => selectedTables.value.has(i.id)));
function toggleTable(id: string, on: boolean) {
  const next = new Set(selectedTables.value);
  if (on) next.add(id);
  else next.delete(id);
  selectedTables.value = next;
}

/** Query cards expanded in place (parameters, history, promotion). */
const expanded = ref<Set<string>>(new Set());
function toggleExpand(id: string) {
  const next = new Set(expanded.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  expanded.value = next;
}

const GROUPS: { kind: ItemKind; label: string; icon: typeof GitBranch }[] = [
  { kind: 'graph', label: ITEM_KIND_PLURALS.graph, icon: GitBranch },
  { kind: 'query', label: ITEM_KIND_PLURALS.query, icon: Terminal },
  { kind: 'table', label: ITEM_KIND_PLURALS.table, icon: Table2 },
  { kind: 'document', label: ITEM_KIND_PLURALS.document, icon: FileText },
  { kind: 'note', label: ITEM_KIND_PLURALS.note, icon: StickyNote },
];

const search = ref('');
const collapsed = ref<Set<ItemKind>>(new Set());
const editingBrief = ref(false);
const briefDraft = ref('');
const composing = ref<'note' | 'markdown' | null>(null);
const draftTitle = ref('');
const draftBody = ref('');
const busy = ref<string | null>(null);

/** Rejected suggestions can be hidden (remembered per browser). */
const HIDE_REJECTED_KEY = 'graphlagoon.case.hideRejected';
const hideRejected = ref(readFlag(HIDE_REJECTED_KEY));
watch(hideRejected, (on) => writeFlag(HIDE_REJECTED_KEY, on));
const rejectedCount = computed(() => store.items.filter((i) => i.status === 'rejected').length);

/**
 * Search: titles and tags at once; from 3 characters, also the text of the files, notes and
 * documents (the server's search, with a snippet of where it matched).
 */
const textHits = ref<Map<string, string | null>>(new Map());
let searchTimer: ReturnType<typeof setTimeout> | null = null;
let searchSeq = 0;
watch(search, (value) => {
  if (searchTimer) clearTimeout(searchTimer);
  const q = value.trim();
  const caseId = store.current?.id;
  if (q.length < 3 || !caseId) {
    textHits.value = new Map();
    return;
  }
  const seq = ++searchSeq;
  searchTimer = setTimeout(async () => {
    try {
      const hits = await api.searchInvestigation(caseId, q);
      if (seq === searchSeq) textHits.value = new Map(hits.map((h) => [h.id, h.match === 'text' ? (h.snippet ?? null) : null]));
    } catch {
      if (seq === searchSeq) textHits.value = new Map(); // titles still filter
    }
  }, 300);
});
onBeforeUnmount(() => searchTimer && clearTimeout(searchTimer));

const visible = computed(() => {
  const q = search.value.trim().toLowerCase();
  return store.items.filter(
    (i) =>
      i.subkind !== 'brief' &&
      !(hideRejected.value && i.status === 'rejected') &&
      (!q || i.title.toLowerCase().includes(q) || i.tags.some((t) => t.toLowerCase().includes(q)) || textHits.value.has(i.id)),
  );
});
const groups = computed(() =>
  GROUPS.map((g) => ({ ...g, items: visible.value.filter((i) => i.kind === g.kind) })).filter((g) => g.items.length),
);
const showRemoved = ref(false);
/** `G3`, `Q2`, `D1`: stable short ids (05 §3: never a raw UUID; see `caseShortIds`). */
const shortIds = computed(() => store.shortIds);

function toggle(kind: ItemKind) {
  const next = new Set(collapsed.value);
  if (next.has(kind)) next.delete(kind);
  else next.add(kind);
  collapsed.value = next;
}

async function run(id: string, action: () => Promise<unknown>, fallback: string) {
  busy.value = id;
  try {
    await action();
  } catch (e) {
    toast.error(getErrorMessage(e, fallback));
  } finally {
    busy.value = null;
  }
}

/** The version the draft started from: a newer one is not overwritten without the person seeing it. */
const briefFrom = ref(0);
function startBrief() {
  briefFrom.value = store.brief.item?.current_version ?? 0;
  briefDraft.value = store.brief.text;
  editingBrief.value = true;
}

/** The brief in the reader: the case's front page, wide enough to read. */
function readBrief() {
  const item = store.brief.item;
  if (!item) return;
  markOpened(item.id);
  emit('select', item);
  viewer.open(item.id);
}
async function copyBriefPrompt() {
  if (!store.current) return;
  try {
    await navigator.clipboard.writeText(briefPrompt(store.current));
    toast.success('Copied: paste it into your agent (Claude Desktop, Claude Code)');
  } catch {
    toast.error('Could not copy: the clipboard is not available here');
  }
}

function saveBrief() {
  run('brief', async () => {
    try {
      await store.saveBrief(briefDraft.value, briefFrom.value || undefined);
    } catch (e) {
      await store.fetchBrief();
      briefFrom.value = store.brief.item?.current_version ?? 0;
      throw e;
    }
    editingBrief.value = false;
  }, 'Failed to save the brief');
}

function compose(kind: 'note' | 'markdown') {
  composing.value = kind;
  draftTitle.value = '';
  draftBody.value = '';
}

function saveDraft() {
  const body = draftBody.value.trim();
  if (!body) return;
  const kind = composing.value;
  run('draft', async () => {
    if (kind === 'note') await store.addNote(null, body);
    else await store.addItem({ kind: 'document', subkind: 'markdown', title: draftTitle.value.trim() || 'Untitled document', content: body });
    composing.value = null;
  }, 'Failed to add');
}

/** Asked first (the × sits beside the title); still undone from the toast or from "Removed". */
async function remove(item: CaseItem) {
  const ok = await confirmAction({
    title: `Remove “${item.title}” from the case?`,
    message: `It leaves the material${isGraphItem(item) ? ' and the canvas' : ''}. Its versions and pins stay in the record, and "Removed" brings it back.`,
    confirmLabel: 'Remove',
    danger: true,
  });
  if (!ok) return;
  run(item.id, async () => {
    await store.removeItem(item.id);
    const pins = item.pinned.length ? ` (its ${item.pinned.length} pinned version${item.pinned.length === 1 ? '' : 's'} stay in the record)` : '';
    toast.undoable(`Removed “${item.title}”${pins}`, () => restore(item));
  }, 'Failed to remove the item');
}

function restore(item: CaseItem) {
  run(item.id, async () => {
    await store.restoreItem(item.id);
    toast.success(`“${item.title}” is back in the material`);
  }, 'Failed to restore the item');
}

function decide(item: CaseItem, status: 'confirmed' | 'rejected') {
  run(item.id, async () => {
    await store.setItemStatus(item.id, status);
    if (status === 'rejected') toast.undoable(`Rejected “${item.title}”`, () => run(item.id, () => store.reopenItem(item.id), 'Failed to reopen'));
  }, 'Failed to update the suggestion');
}

function pin(item: CaseItem) {
  run(item.id, async () => {
    const v = await store.pinItem(item.id);
    if (v) toast.success(`Pinned as evidence ${store.evidenceLabel(v.item_id ?? item.id, v.version)} (v${v.version})`);
  }, 'Failed to pin');
}

function rerun(item: CaseItem) {
  run(item.id, async () => {
    const updated = await store.runQuery(item.id);
    const run = updated?.latest?.run as Record<string, unknown> | undefined;
    if (run) toast.success(`Ran “${item.title}”: ${run.row_count ?? '?'} rows in ${run.duration_ms ?? '?'} ms`);
  }, 'Failed to run the query');
}

const authorChip = (item: CaseItem) => (item.author_email === auth.email ? 'you' : item.author_email.split('@')[0]);
const lastRun = (item: CaseItem) => item.latest?.run as { row_count?: number; duration_ms?: number; run_by?: string; author_kind?: string } | null | undefined;
const timeAgo = (iso?: string | null) => formatRelative(iso);
</script>

<template>
  <aside
    class="material"
    :class="{ dragging }"
    tabindex="0"
    data-testid="case-items-panel"
    @dragover.prevent="dragging = canEdit"
    @dragleave="dragging = false"
    @drop.prevent="onDrop"
    @paste="onPaste"
  >
    <div v-if="dragging" class="drop-hint" data-testid="items-drop-hint">
      {{ can('investigation.upload') ? 'Drop to add to the case (files, text, URL or TSV)' : 'Drop text, a URL or TSV to add it (adding files needs the upload permission)' }}
    </div>
    <header class="head">
      <h2>Material</h2>
      <!-- No suggestion count here: the header's badge is the one place it shows (and opens the list). -->
      <span class="spacer"></span>
      <template v-if="canEdit">
        <button class="btn btn-primary btn-sm" data-testid="items-add" @click="emit('add')"><Plus :size="14" /> Add</button>
        <button v-if="can('investigation.upload')" class="btn btn-outline btn-sm" title="Upload a file" data-testid="items-upload" @click="emit('upload')">
          <Upload :size="14" />
        </button>
      </template>
      <button class="btn btn-outline btn-sm fold" aria-label="Hide the material" title="Hide the material (more room for the canvas)" data-testid="material-collapse" @click="emit('collapse')">«</button>
    </header>

    <section class="brief" data-testid="case-brief">
      <div class="brief-head">
        <strong>★ Brief</strong>
        <span v-if="store.brief.item" class="chip" :class="store.brief.item.latest?.author_kind">
          <Bot v-if="store.brief.item.latest?.author_kind === 'agent'" :size="11" /><User v-else :size="11" />
          v{{ store.brief.item.current_version }}
        </span>
        <span v-if="store.brief.item && isNew(store.brief.item)" class="new-count" title="Rewritten since your last visit" data-testid="brief-new">updated</span>
        <span class="spacer"></span>
        <button v-if="store.brief.item && store.brief.text && !editingBrief" class="link-btn" title="Read the brief where the canvas is; from v2 on it shows what changed" data-testid="brief-read" @click="readBrief">Read</button>
        <button v-if="canEdit && !editingBrief && !store.briefError" class="link-btn" data-testid="brief-edit" @click="startBrief">
          {{ store.brief.text ? 'Edit' : 'Write' }}
        </button>
      </div>
      <template v-if="editingBrief">
        <textarea v-model="briefDraft" rows="6" class="form-control mono" placeholder="# What this case is about…" data-testid="brief-input"></textarea>
        <div class="row">
          <p v-if="store.brief.item && briefFrom !== store.brief.item.current_version" class="conflict" data-testid="brief-conflict">
            {{ store.brief.item.latest ? authorText(store.brief.item.latest, auth.email) : 'Someone' }} rewrote the brief while you were editing. <button type="button" class="link-btn" @click="readBrief">Read it</button> before saving over it.
          </p>
          <button class="btn btn-primary btn-sm" :disabled="busy === 'brief'" data-testid="brief-save" @click="saveBrief">Save version</button>
          <button class="btn btn-outline btn-sm" @click="editingBrief = false">Cancel</button>
        </div>
      </template>
      <p v-else-if="store.briefError" class="muted" data-testid="brief-error">
        Could not load the brief. <button class="link-btn" @click="store.fetchBrief().catch(() => {})">Retry</button>
      </p>
      <!-- v-html: escape-first renderer only (utils/markdown) -->
      <div v-else-if="store.brief.text" class="brief-text case-markdown" data-testid="brief-text" v-html="renderMarkdown(store.brief.text)"></div>
      <template v-else>
        <p class="muted">No brief yet. An agent usually writes it.</p>
        <button v-if="store.current" class="link-btn" title="Copies what to paste into Claude Desktop or Claude Code, connected to this app's MCP server" data-testid="brief-ask-agent" @click="copyBriefPrompt">Copy the request for an agent</button>
      </template>
    </section>

    <div class="search-row">
      <input v-model="search" class="form-control search" placeholder="Search titles, tags and text…" aria-label="Search the material" data-testid="items-search" />
      <label v-if="rejectedCount" class="muted hide-rejected">
        <input v-model="hideRejected" type="checkbox" data-testid="items-hide-rejected" /> hide {{ rejectedCount }} rejected
      </label>
    </div>
    <p v-if="search.trim() && store.items.length && !visible.length" class="muted" data-testid="items-no-match">No item matches “{{ search.trim() }}”.</p>

    <div v-if="!store.items.length" class="empty" data-testid="items-empty">
      <p>Nothing in the case yet. Add a recent exploration, upload a file, or write a note.</p>
      <button v-if="canEdit" class="btn btn-primary btn-sm" data-testid="items-empty-add" @click="emit('add')"><Plus :size="14" /> Add exploration</button>
    </div>

    <section v-for="g in groups" :key="g.kind" class="group" :data-testid="`items-group-${g.kind}`">
      <button class="group-head" @click="toggle(g.kind)">
        <span>{{ collapsed.has(g.kind) ? '▸' : '▾' }}</span>
        <component :is="g.icon" :size="13" />
        {{ g.label }} <span class="muted">{{ g.items.length }}</span>
        <span v-if="g.items.some(isNew)" class="new-count" :data-testid="`items-new-${g.kind}`">{{ g.items.filter(isNew).length }} new</span>
      </button>
      <template v-if="!collapsed.has(g.kind)">
        <div v-if="g.kind === 'table' && selectedTables.size && canEdit" class="ops-bar" data-testid="table-ops-bar">
          <span class="muted">{{ selectedTables.size }} selected</span>
          <button class="link-btn" :disabled="selectedTables.size < 2" data-testid="table-op-join" @click="tableOp = 'join'">Join</button>
          <button class="link-btn" :disabled="selectedTables.size !== 2" data-testid="table-op-compare" @click="tableOp = 'compare'">Compare</button>
          <button class="link-btn" data-testid="table-op-enrichment" @click="tableOp = 'enrichment'">Promote in bulk</button>
          <button class="link-btn" data-testid="table-op-graph" @click="tableOp = 'graph'">Merge into the graph</button>
          <button class="link-btn muted" @click="selectedTables = new Set()">clear</button>
        </div>
        <div
          v-for="item in g.items"
          :key="item.id"
          class="row item"
          :class="{ suggested: item.status === 'suggested', rejected: item.status === 'rejected', active: activeItem === item.id }"
          :data-testid="`item-${item.id}`"
          role="button"
          tabindex="0"
          :aria-label="`${item.title} (${shortIds.get(item.id) ?? item.kind})`"
          :aria-current="activeItem === item.id ? 'true' : undefined"
          :title="item.title"
          @click="pick(item)"
          @dblclick="item.kind !== 'graph' && item.current_version > 0 && viewer.open(item.id)"
          @keydown.enter.self.prevent="pick(item)"
          @keydown.space.self.prevent="pick(item)"
        >
          <input
            v-if="isGraphItem(item) && item.accessible"
            type="checkbox"
            :checked="store.canvasIds.has(item.id)"
            title="On canvas (adds it to the graphs shown)"
            :aria-label="`${item.title} on canvas`"
            :data-testid="`item-canvas-${item.id}`"
            @click.stop
            @change="store.toggleCanvas(item.id, ($event.target as HTMLInputElement).checked)"
          />
          <Lock v-else-if="isGraphItem(item)" :size="12" class="muted" title="Restricted: you cannot read this item's context" />
          <component :is="GLYPHS[itemGlyph(item)]" v-else :size="13" class="glyph" :title="GLYPH_LABELS[itemGlyph(item)]" :data-testid="`item-glyph-${item.id}`" :data-glyph="itemGlyph(item)" />
          <span v-if="isGraphItem(item)" class="ring" :style="{ borderColor: store.sourceColors[item.id] }"></span>
          <span class="title" :title="item.title">{{ item.title }}</span>
          <span v-if="isNew(item)" class="new-dot" title="New since your last visit" aria-label="New since your last visit" :data-testid="`item-new-${item.id}`"></span>
          <span class="short muted">{{ shortIds.get(item.id) }}</span>
          <!-- Only others' work is marked, an agent's by its icon (the name is in the tooltip and the inspector): the title needs the room. -->
          <span v-if="item.author_kind === 'agent' || item.author_email !== auth.email" class="chip" :class="item.author_kind" :title="authorText(item, auth.email)" :data-testid="`item-author-${item.id}`">
            <Bot v-if="item.author_kind === 'agent'" :size="12" :aria-label="authorText(item, auth.email)" /><template v-else><User :size="11" />{{ authorChip(item) }}</template>
          </span>
          <span v-if="item.pinned.length" class="badge pin" :title="`${item.pinned.length} pinned version(s)`" :data-testid="`item-pinned-${item.id}`">
            <Pin :size="10" /> v{{ item.pinned[item.pinned.length - 1].version }}
          </span>
          <AlertTriangle v-if="store.sourceErrors[item.id]" :size="12" class="warn" :title="store.sourceErrors[item.id]" :data-testid="`item-error-${item.id}`" />
          <RouterLink
            v-if="item.subkind === 'exploration_ref' && store.current && explorationUrl(item, store.current.id)"
            :to="explorationUrl(item, store.current.id)!"
            class="badge live"
            title="Open the exploration"
            :aria-label="`Open the exploration ${item.title}`"
            :data-testid="`item-open-exploration-${item.id}`"
            @click.stop
          ><ExternalLink :size="10" /></RouterLink>
          <span v-if="item.status === 'suggested'" class="badge suggested-badge" :data-testid="`item-suggested-${item.id}`">suggested</span>
          <span class="actions" @click.stop>
            <button
              v-if="isGraphItem(item) && item.accessible && store.readableGraphItems.length > 1"
              class="link-btn only"
              title="Show only this graph on the canvas"
              :aria-label="`Show only ${item.title} on the canvas`"
              :data-testid="`item-only-${item.id}`"
              @click="store.showOnly(item.id)"
            >only</button>
            <input
              v-if="item.kind === 'table' && canEdit"
              type="checkbox"
              class="pick"
              title="Select to join, compare or promote"
              :checked="selectedTables.has(item.id)"
              :data-testid="`item-select-${item.id}`"
              @change="toggleTable(item.id, ($event.target as HTMLInputElement).checked)"
            />
            <button v-if="item.kind === 'query'" class="link-btn" title="Parameters, history, promote" :aria-label="`Parameters and history of ${item.title}`" :aria-expanded="expanded.has(item.id)" :data-testid="`item-expand-${item.id}`" @click="toggleExpand(item.id)">
              {{ expanded.has(item.id) ? '▾' : '▸' }}
            </button>
            <template v-if="item.status === 'suggested' && canEdit">
              <button class="link-btn ok" title="Confirm the suggestion" :aria-label="`Confirm ${item.title}`" :disabled="busy === item.id" :data-testid="`item-confirm-${item.id}`" @click="decide(item, 'confirmed')">✓</button>
              <button class="link-btn danger" title="Reject the suggestion" :aria-label="`Reject ${item.title}`" :disabled="busy === item.id" :data-testid="`item-reject-${item.id}`" @click="decide(item, 'rejected')">✕</button>
            </template>
            <button v-if="canEdit && item.kind === 'query'" class="link-btn" title="Run again" :aria-label="`Run ${item.title} again`" :disabled="busy === item.id" :data-testid="`item-run-${item.id}`" @click="rerun(item)">▶</button>
            <button v-if="canEdit && (item.current_version || item.subkind === 'exploration_ref')" class="link-btn" title="Pin this version as evidence" :aria-label="`Pin ${item.title} as evidence`" :disabled="busy === item.id" :data-testid="`item-pin-${item.id}`" @click="pin(item)">
              <Pin :size="12" />
            </button>
            <button v-if="canEdit" class="link-btn danger" title="Remove from the case" :aria-label="`Remove ${item.title}`" :disabled="busy === item.id" :data-testid="`item-remove-${item.id}`" @click="remove(item)">×</button>
          </span>
          <div v-if="item.kind === 'query'" class="sub muted">
            <template v-if="lastRun(item)">
              last run {{ timeAgo(item.latest?.created_at) }} · {{ lastRun(item)!.row_count ?? '?' }} rows · {{ lastRun(item)!.duration_ms ?? '?' }} ms
              · by {{ lastRun(item)!.author_kind === 'agent' ? 'agent' : lastRun(item)!.run_by }} · {{ item.current_version }} run{{ item.current_version === 1 ? '' : 's' }}
            </template>
            <template v-else>never run · {{ item.query?.language }} → {{ item.query?.output }}</template>
          </div>
          <QueryItemCard v-if="item.kind === 'query' && expanded.has(item.id)" :item="item" :can-edit="canEdit" />
          <div v-if="textHits.get(item.id)" class="sub muted snippet" :data-testid="`item-snippet-${item.id}`">… {{ textHits.get(item.id) }} …</div>
        </div>
      </template>
    </section>

    <section v-if="store.removedItems.length" class="group removed" data-testid="items-removed">
      <button class="group-head" :aria-expanded="showRemoved" @click="showRemoved = !showRemoved">
        <span>{{ showRemoved ? '▾' : '▸' }}</span>
        Removed <span class="muted">{{ store.removedItems.length }}</span>
      </button>
      <template v-if="showRemoved">
        <div v-for="item in store.removedItems" :key="item.id" class="row item removed-row" :data-testid="`removed-${item.id}`">
          <span class="title" :title="item.title">{{ item.title }}</span>
          <span class="short muted">{{ shortIds.get(item.id) }}</span>
          <span class="spacer"></span>
          <button
            v-if="canEdit"
            class="link-btn"
            :disabled="busy === item.id"
            :aria-label="`Restore ${item.title}`"
            :data-testid="`item-restore-${item.id}`"
            @click="restore(item)"
          >restore</button>
        </div>
      </template>
    </section>

    <TableOpsDialog
      v-if="tableOp && store.current"
      :investigation-id="store.current.id"
      :op="tableOp"
      :items="opItems"
      @close="tableOp = null"
      @done="selectedTables = new Set()"
    />

    <div v-if="canEdit" class="compose">
      <template v-if="composing">
        <input v-if="composing === 'markdown'" v-model="draftTitle" class="form-control" placeholder="Title" data-testid="compose-title" />
        <textarea v-model="draftBody" rows="4" class="form-control mono" :placeholder="composing === 'note' ? 'A note…' : '# Markdown…'" data-testid="compose-body"></textarea>
        <div class="row">
          <button class="btn btn-primary btn-sm" :disabled="!draftBody.trim() || busy === 'draft'" data-testid="compose-save" @click="saveDraft">Add</button>
          <button class="btn btn-outline btn-sm" @click="composing = null">Cancel</button>
        </div>
      </template>
      <div v-else class="row">
        <button class="link-btn" data-testid="compose-note" @click="compose('note')"><StickyNote :size="12" /> Note</button>
        <button class="link-btn" data-testid="compose-markdown" @click="compose('markdown')"><FileText :size="12" /> Markdown</button>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.material.dragging {
  outline: 2px dashed var(--color-primary);
  outline-offset: -4px;
}

.drop-hint {
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--color-primary) 10%, transparent);
  color: var(--color-primary);
  font-size: 12px;
}

.ops-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 4px 6px;
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-sm);
  font-size: 12px;
}

.pick {
  margin: 0 2px;
}

.material {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
  padding: 10px 12px;
  overflow-y: auto;
  border-right: 1px solid var(--border-color);
  background: var(--color-surface);
  font-size: 13px;
}

.head {
  display: flex;
  align-items: center;
  gap: 6px;
}

.head h2 {
  margin: 0;
  font-size: 12px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-muted);
}

.spacer {
  flex: 1;
}


/* The fold button shares the header with Add and Upload: kept narrow so nothing wraps. */
.head .fold {
  min-width: 24px;
  padding-inline: 6px;
}

.brief {
  padding: 8px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
}

.brief-head {
  display: flex;
  align-items: center;
  gap: 6px;
}

.brief-text {
  max-height: 160px;
  margin: 6px 0 0;
  overflow: auto;
  font-size: 12px;
}

.search-row {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.search {
  font-size: 12px;
}

.hide-rejected {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.snippet {
  font-style: italic;
  overflow-wrap: anywhere;
}

.removed-row .title {
  color: var(--text-muted);
  text-decoration: line-through;
}

.item:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: -2px;
}

.empty {
  padding: 12px;
  color: var(--text-muted);
}

.empty p {
  margin: 0 0 8px;
}

.group-head {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 4px 0;
  border: none;
  background: none;
  font: inherit;
  font-weight: 600;
  cursor: pointer;
  color: var(--text-color);
}

.row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.item {
  padding: 4px 6px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  cursor: pointer;
}

.item:hover,
.item.active {
  background: var(--color-bg-muted);
}

.item.suggested {
  background: var(--color-suggested-bg);
  border: 1px dashed var(--color-suggested-fg);
}

.item.rejected {
  opacity: 0.5;
  text-decoration: line-through;
}

.title {
  flex: 1;
  min-width: 48px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.short {
  font-size: 11px;
}

.glyph {
  flex-shrink: 0;
  color: var(--text-muted);
}

.new-dot {
  flex-shrink: 0;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--color-primary);
}

.brief-head .new-count {
  margin-left: 0;
}

.new-count {
  margin-left: auto;
  padding: 0 6px;
  border-radius: 8px;
  background: var(--color-primary-subtle);
  color: var(--color-primary);
  font-size: 11px;
  font-weight: 500;
}

.ring {
  width: 10px;
  height: 10px;
  border: 2px solid;
  border-radius: 50%;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 0 6px;
  border-radius: var(--radius-pill);
  background: var(--border-color);
  font-size: 11px;
}

.chip.agent {
  background: var(--color-agent-subtle);
  color: var(--color-agent);
}

.badge {
  font-size: 11px;
}

.badge.pin {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  color: var(--color-primary);
}

.suggested-badge {
  color: var(--color-suggested-fg);
}

.actions {
  display: inline-flex;
  gap: 4px;
}

/* "only" shows on hover and keyboard focus, and takes no room otherwise (the column is narrow). */
.actions .only {
  display: none;
  font-size: 11px;
}

.item:hover .actions .only,
.item:focus-within .actions .only {
  display: inline;
}

a.badge.live {
  display: inline-flex;
  align-items: center;
  color: var(--color-primary);
}

.warn {
  color: var(--color-warning, #d97706);
  flex-shrink: 0;
}

.sub {
  flex-basis: 100%;
  font-size: 11px;
}

.link-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 0 2px;
  border: none;
  background: none;
  font: inherit;
  font-size: 12px;
  color: var(--color-primary);
  cursor: pointer;
}

/* Row actions are small glyphs: the hit area is not (WCAG 2.5.8, 24 px). */
.actions .link-btn,
.actions input[type='checkbox'] {
  justify-content: center;
  min-width: 24px;
  min-height: 24px;
}

.item > input[type='checkbox'] {
  width: 16px;
  height: 16px;
}

.link-btn.ok {
  color: var(--color-success-text);
}

.link-btn.danger {
  color: var(--color-error);
}

.compose {
  padding-top: 6px;
  border-top: 1px solid var(--border-color);
}

.mono {
  font-family: var(--font-mono, monospace);
  font-size: 12px;
}

.muted {
  color: var(--text-muted);
}
.conflict {
  flex-basis: 100%;
  margin: 0;
  font-size: 12px;
  color: var(--color-suggested-fg);
}
</style>
