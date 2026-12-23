<script setup lang="ts">
/** A colored initial, the same for one speaker all over the board: who is talking, at a glance. */
import { computed } from 'vue';
import { useCaseTeamStore } from '@/stores/caseTeam';
import type { MessageAuthor } from '@/types/caseTeam';

const props = defineProps<{ author: MessageAuthor }>();
const COLORS = ['#475569', '#9a3412', '#6d28d9', '#0369a1', '#a21caf', '#15803d', '#b45309', '#be123c'];
const team = useCaseTeamStore();
const agents = computed(() => team.summary.agents.map((a) => `${a.name}|${a.for}`).sort());
const name = computed(() => (props.author.author_kind === 'agent' ? (props.author.agent_name ?? 'agent').split(' / ').pop()! : props.author.author_email));
const color = computed(() => {
  if (props.author.author_kind === 'human') return 'var(--color-primary)';
  // By their place among the case's agents, so that two of them do not share one until there are more than colors.
  const at = agents.value.indexOf(`${props.author.agent_name}|${props.author.author_email}`);
  return COLORS[(at < 0 ? 0 : at) % COLORS.length];
});
</script>

<template>
  <span class="avatar" :class="author.author_kind" :style="{ background: color }" aria-hidden="true">{{ name[0]?.toUpperCase() }}</span>
</template>

<style scoped>
.avatar { display: inline-flex; flex: none; align-items: center; justify-content: center; width: 22px; height: 22px; border-radius: 6px; font-size: 11px; font-weight: 700; color: #fff; }
.avatar.human { border-radius: 50%; }
</style>
