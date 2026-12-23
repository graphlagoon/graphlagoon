<script setup lang="ts">
/**
 * The journal by agent: one lane each, steps in order, an arrow where a version was used to
 * make another. Steps are evenly spaced (the time is on each): a night without work would
 * otherwise push everything into two corners.
 */
import { computed, nextTick, onMounted, ref } from 'vue';
import { laneMarks, type LaneMark } from '@/utils/caseTeam';
import { formatDate } from '@/utils/format';
import AuthorTag from './AuthorTag.vue';
import type { InvestigationEvent } from '@/types/investigation';

const props = defineProps<{ events: InvestigationEvent[]; nameOf?: (target: string) => string }>();
const emit = defineEmits<{ 'select-item': [id: string]; 'open-thread': [id: string] }>();

const COL = 150, ROW = 58, TOP = 24, MARK = 26;
const lanes = computed(() => laneMarks(props.events, props.nameOf));
const row = computed(() => new Map(lanes.value.lanes.map((l, i) => [l.key, i])));
const pos = computed(() => new Map(lanes.value.marks.map((m) => [m.id, { x: m.column * COL + COL / 2, y: TOP + row.value.get(m.lane)! * ROW + 14 }])));
const width = computed(() => lanes.value.marks.length * COL);
const height = computed(() => TOP + lanes.value.lanes.length * ROW);
const arrows = computed(() =>
  lanes.value.arrows.map(({ from, to }) => {
    const [a, b] = [pos.value.get(from)!, pos.value.get(to)!];
    const down = Math.sign(b.y - a.y);
    return down === 0
      ? { key: `${from}${to}`, d: `M${a.x} ${a.y + MARK / 2} C${a.x} ${a.y + 32} ${b.x} ${b.y + 32} ${b.x} ${b.y + MARK / 2 + 5}` }
      : { key: `${from}${to}`, d: `M${a.x} ${a.y + (down * MARK) / 2} L${b.x} ${b.y - down * (MARK / 2 + 5)}` };
  }),
);
/** The day is written where it changes. */
const time = (m: LaneMark, i: number) => {
  const full = formatDate(m.at);
  return i === 0 || formatDate(lanes.value.marks[i - 1].at).slice(0, 10) !== full.slice(0, 10) ? full : full.slice(11);
};
const TONES: Record<LaneMark['tone'], string> = { made: 'made', agree: 'agree', disagree: 'disagree', ask: 'ask', took: 'work', settled: '', decided: 'decided' };
const open = (m: LaneMark) => (m.threadId ? emit('open-thread', m.threadId) : m.itemId && emit('select-item', m.itemId));

const scroller = ref<HTMLElement | null>(null);
/** It opens at the latest steps: say that earlier ones are to the left. */
const earlier = ref(false);
const onScroll = () => { earlier.value = (scroller.value?.scrollLeft ?? 0) > 0; };
onMounted(async () => {
  await nextTick();
  scroller.value?.scrollTo?.({ left: scroller.value.scrollWidth });
  onScroll();
});
</script>

<template>
  <div v-if="lanes.marks.length" class="lanes" data-testid="agent-lanes">
    <p class="ct-muted key">An arrow means “was used to make”. <button v-if="earlier" class="ct-link" data-testid="lanes-earlier" @click="scroller?.scrollBy({ left: -scroller.clientWidth * 0.8, behavior: 'smooth' })">← Earlier steps</button></p>
    <div class="cols">
      <div class="names" :style="{ paddingTop: `${TOP}px` }">
        <div v-for="l in lanes.lanes" :key="l.key" class="name" :style="{ height: `${ROW}px` }">
          <AuthorTag v-if="l.name" :author="{ author_kind: 'agent', agent_name: l.name, author_email: l.for }" /><strong v-else>People</strong>
        </div>
      </div>
      <div ref="scroller" class="scroll" tabindex="0" aria-label="Steps in order" @scroll="onScroll">
        <div class="board" :style="{ width: `${width}px`, height: `${height}px` }">
          <svg :width="width" :height="height" aria-hidden="true">
            <defs><marker id="lane-arrow" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0 0L8 4L0 8z" /></marker></defs>
            <path v-for="a in arrows" :key="a.key" class="arrow" :d="a.d" marker-end="url(#lane-arrow)" />
          </svg>
          <span v-for="(m, i) in lanes.marks" :key="`t${m.id}`" class="ct-muted time" :style="{ left: `${m.column * COL}px`, width: `${COL}px` }">{{ time(m, i) }}</span>
          <component
            :is="m.itemId || m.threadId ? 'button' : 'span'"
            v-for="m in lanes.marks"
            :key="m.id"
            class="ct-tag mark"
            :class="TONES[m.tone]"
            :title="m.text"
            :style="{ left: `${pos.get(m.id)!.x}px`, top: `${pos.get(m.id)!.y}px`, maxWidth: `${COL - 8}px`, height: `${MARK}px` }"
            :data-testid="`lane-mark-${m.id}`"
            @click="open(m)"
          ><span>{{ m.text }}</span></component>
        </div>
      </div>
    </div>
  </div>
  <p v-else class="ct-muted" data-testid="agent-lanes-empty">Nothing to lay out yet: this shows versions, positions, messages, tasks taken and decisions.</p>
</template>

<style scoped>
.key { padding-bottom: 2px; }
.cols { display: flex; }
.names { flex: none; width: 180px; }
.name { padding-top: 4px; overflow: hidden; }
.scroll { flex: 1; min-width: 0; overflow-x: auto; }
.board { position: relative; }
.board > svg { position: absolute; inset: 0; overflow: visible; }
.arrow { fill: none; stroke: #94a3b8; stroke-width: 1.5; }
marker path { fill: #94a3b8; }
.time { position: absolute; top: 0; font-size: 11px; text-align: center; }
.mark { position: absolute; transform: translate(-50%, -50%); border: 1px solid transparent; font-family: inherit; }
.mark span { overflow: hidden; text-overflow: ellipsis; }
button.mark { cursor: pointer; }
.mark.made { background: var(--color-surface); border-color: var(--border-color); color: var(--color-text); }
.mark.decided { background: var(--color-primary); color: #fff; }
</style>
