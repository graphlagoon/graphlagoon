<script setup lang="ts">
/** Where each artifact came from, sources on the left: which version each one used, and what is out of date. */
import { computed, ref } from 'vue';
import { Clock, X } from 'lucide-vue-next';
import { useCaseTeamStore } from '@/stores/caseTeam';
import { useInvestigationStore } from '@/stores/investigation';
import { itemKindLabel } from '@/utils/investigationStatus';
import { originGraph } from '@/utils/caseTeam';
import AuthorTag from './AuthorTag.vue';
import type { CaseItem } from '@/types/investigation';

defineProps<{ selectedId?: string | null }>();
const emit = defineEmits<{ select: [item: CaseItem]; close: [] }>();
const team = useCaseTeamStore();
const store = useInvestigationStore();

const W = 200, H = 104, GAP_X = 84, GAP_Y = 24, PAD = 24;
const onlyOutdated = ref(false);
const graph = computed(() => originGraph(store.items));
const outdatedIds = computed(() => new Set(graph.value.edges.filter((e) => e.outdated).map((e) => e.to)));
const at = computed(() => new Map(graph.value.nodes.map((n) => [n.item.id, { x: PAD + n.column * (W + GAP_X), y: PAD + n.row * (H + GAP_Y) }])));
const width = computed(() => PAD * 2 + W + Math.max(0, ...graph.value.nodes.map((n) => n.column)) * (W + GAP_X));
const height = computed(() => PAD * 2 + H + Math.max(0, ...graph.value.nodes.map((n) => n.row)) * (H + GAP_Y));
const lines = computed(() =>
  graph.value.edges.map((e) => {
    const [a, b] = [at.value.get(e.from)!, at.value.get(e.to)!];
    const [x1, y1, x2, y2] = [a.x + W, a.y + H / 2, b.x - 6, b.y + H / 2];
    return { ...e, key: `${e.from}:${e.to}`, d: `M${x1} ${y1} C${x1 + GAP_X / 2} ${y1} ${x2 - GAP_X / 2} ${y2} ${x2} ${y2}`, lx: x2 - 30, ly: y2 - 7 };
  }),
);
const dim = (id: string) => onlyOutdated.value && !outdatedIds.value.has(id) && !graph.value.edges.some((e) => e.outdated && e.from === id);
const question = (id: string) => team.openThreads.some((t) => t.target === id && !t.messages[0].stance);
const label = (i: CaseItem) => `${i.title}, v${i.current_version}${outdatedIds.value.has(i.id) ? ', out of date' : ''}`;
</script>

<template>
  <section class="origin" aria-label="Where each artifact came from" data-testid="item-origin" @keydown.esc.stop="emit('close')">
    <header>
      <strong>Origin</strong>
      <span class="ct-muted">what each artifact was made from</span>
      <span class="spacer"></span>
      <label v-if="outdatedIds.size" class="ct-muted"><input v-model="onlyOutdated" type="checkbox" data-testid="origin-outdated" /> only out of date · {{ outdatedIds.size }}</label>
      <button class="btn btn-outline btn-sm" aria-label="Close the origin" data-testid="origin-close" @click="emit('close')"><X :size="14" /></button>
    </header>
    <div class="scroll">
      <div v-if="graph.nodes.length" class="board" :style="{ width: `${width}px`, height: `${height}px` }">
        <svg :width="width" :height="height" aria-hidden="true">
          <defs>
            <marker id="origin-arrow" class="head" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0 0L8 4L0 8z" /></marker>
            <marker id="origin-arrow-old" class="head old-head" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0 0L8 4L0 8z" /></marker>
          </defs>
          <g v-for="l in lines" :key="l.key" :class="{ old: l.outdated }">
            <path :d="l.d" :marker-end="`url(#origin-arrow${l.outdated ? '-old' : ''})`" />
            <text :x="l.lx" :y="l.ly">{{ l.version ? `v${l.version}` : 'live' }}</text>
          </g>
        </svg>
        <button
          v-for="n in graph.nodes"
          :key="n.item.id"
          class="card"
          :class="{ old: outdatedIds.has(n.item.id), on: selectedId === n.item.id, dim: dim(n.item.id) }"
          :style="{ left: `${at.get(n.item.id)!.x}px`, top: `${at.get(n.item.id)!.y}px`, width: `${W}px`, height: `${H}px` }"
          :aria-label="label(n.item)"
          :data-testid="`origin-${n.item.id}`"
          @click="emit('select', n.item)"
        >
          <span class="ct-muted">{{ itemKindLabel(n.item.kind) }}{{ n.item.current_version ? ` · v${n.item.current_version}` : ' · live' }}</span>
          <strong :title="n.item.title">{{ n.item.title }}</strong>
          <AuthorTag :author="{ author_kind: n.item.latest?.author_kind ?? n.item.author_kind, author_email: n.item.latest?.created_by ?? n.item.author_email, agent_name: n.item.latest?.agent_name ?? n.item.agent_name }" />
          <span v-if="outdatedIds.has(n.item.id)" class="ct-tag old"><Clock :size="12" aria-hidden="true" />Out of date</span>
          <span v-else-if="question(n.item.id)" class="ct-tag ask">open question</span>
        </button>
      </div>
      <p v-else class="ct-muted empty">No artifact of this case says what it was made from yet. Agents record it with <code>based_on</code>; joined tables do by themselves.</p>
      <p v-if="graph.nodes.length && graph.unlinked.length" class="ct-muted empty" data-testid="origin-unlinked">
        No source recorded: {{ graph.unlinked.map((i) => i.title).join(', ') }}
      </p>
    </div>
  </section>
</template>

<style scoped>
.origin { position: absolute; inset: 0; z-index: 14; display: flex; flex-direction: column; background: var(--color-bg-subtle); }
header { display: flex; align-items: center; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--border-color); background: var(--color-surface); }
.spacer { flex: 1; }
.scroll { flex: 1; min-height: 0; overflow: auto; }
.board { position: relative; }
.board > svg { position: absolute; inset: 0; }
path { fill: none; stroke: #94a3b8; stroke-width: 1.75; }
.head path { stroke: none; fill: #94a3b8; }
.old-head path { fill: var(--color-suggested-fg); }
text { font-size: 12px; text-anchor: middle; fill: var(--color-text-muted); }
.old path { stroke: var(--color-suggested-fg); stroke-dasharray: 5 4; }
.old text { fill: var(--color-suggested-fg); font-weight: 600; }
.card { position: absolute; display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 8px 10px; overflow: hidden; border: 1px solid var(--border-color); border-radius: var(--radius-lg); background: var(--color-surface); font: inherit; font-size: 13px; text-align: left; color: var(--color-text); cursor: pointer; }
.card strong { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.card.old { border: 2px dashed var(--color-suggested-fg); }
.card.on, .card:hover { box-shadow: 0 0 0 2px var(--color-primary-accent-subtle); }
.card.dim { opacity: 0.4; }
.empty { padding: 16px 24px; max-width: 640px; }
</style>
