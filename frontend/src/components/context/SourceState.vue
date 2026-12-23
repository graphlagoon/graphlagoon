<script setup lang="ts">
/** How the last question to a source went: an icon and words, never color alone. */
import { computed } from 'vue';
import { Check, Clock, Minus, X } from 'lucide-vue-next';
import type { SourceStatus } from '@/types/contextSources';
import { stateLabel } from '@/utils/contextSources';

const props = defineProps<{ source: SourceStatus; detail?: boolean }>();
const ICONS = { good: Check, warn: Clock, bad: X, none: Minus };
const label = computed(() => stateLabel(props.source));
</script>

<template>
  <div v-if="label" data-testid="source-state" :data-state="source.state">
    <span class="cx-state" :class="label.tone"><component :is="ICONS[label.tone]" :size="12" aria-hidden="true" />{{ label.text }}</span>
    <p v-if="detail && label.detail" class="cx-muted">{{ label.detail }}</p>
  </div>
</template>
