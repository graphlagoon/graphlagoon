<script setup lang="ts">
/** Would an agent find what this context can answer? The same search `list_contexts` runs. */
import { ref } from 'vue';
import { api } from '@/services/api';
import type { ContextSearch, MatchedSource } from '@/types/contextSources';
import type { GraphContext } from '@/types/graph';
import { getErrorMessage } from '@/utils/errorMessage';

const props = defineProps<{ context: GraphContext }>();
const emit = defineEmits<{ sources: [] }>();
const q = ref('');
const asked = ref('');
const busy = ref(false);
const error = ref('');
const found = ref<ContextSearch | null>(null);
const shown = ref<MatchedSource | null>(null);
const agentsOn = window.__GRAPH_LAGOON_CONFIG__?.agents_enabled === true;

async function search() {
  const text = q.value.trim();
  if (!text || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    found.value = await api.searchContexts(text, props.context.id);
    asked.value = text;
    shown.value = found.value.contexts[0]?.matched_sources[0] ?? null;
  } catch (e) {
    error.value = getErrorMessage(e, 'The search failed');
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="cx-cols" data-testid="context-agents">
    <section class="cx-card">
      <h2>Would an agent find it?</h2>
      <p class="cx-muted">Type what an agent would look for. It is the search agents use, over this context only.</p>
      <p v-if="!agentsOn" class="cx-note">Agents are turned off on this server. You can prepare the descriptions all the same.</p>
      <form class="cx-row search" @submit.prevent="search">
        <input v-model="q" type="search" class="form-control" aria-label="What an agent would look for" placeholder="failed card payments" data-testid="agents-search" />
        <button class="btn btn-primary" :disabled="busy || !q.trim()">{{ busy ? 'Searching…' : 'Search' }}</button>
      </form>
      <p v-if="error" class="cx-error" role="alert">{{ error }}</p>
      <div v-if="found" aria-live="polite" data-testid="agents-found">
        <template v-if="found.contexts.length">
          <p class="cx-row"><span class="cx-state" :class="found.partial ? 'warn' : 'good'">{{ found.partial ? 'Found, but not every word' : 'Found' }}</span></p>
          <button v-for="s in found.contexts[0].matched_sources" :key="s.name" type="button" class="hit" :class="{ on: shown?.name === s.name }" :aria-pressed="shown?.name === s.name" @click="shown = s">
            <b>{{ s.label || s.name }}</b><span class="cx-muted">{{ s.answers || 'No description' }}</span>
          </button>
          <p v-if="!found.contexts[0].matched_sources.length" class="cx-muted">The context’s own name, description or tags match, but none of its sources. The agent would have to read the whole context.</p>
        </template>
        <template v-else>
          <p class="cx-row"><span class="cx-state bad">Not found</span></p>
          <p class="cx-muted">No text of this context or of its sources says “{{ asked }}”. If a source answers it, say so in its description, in the words people would use.
            <button v-if="context.enrichment_tables?.length" type="button" class="cx-link" @click="emit('sources')">Go to the sources</button></p>
        </template>
      </div>
    </section>
    <section class="cx-card">
      <h2>What the agent gets</h2>
      <template v-if="shown">
        <p class="cx-muted">Enough to ask it at once: <code>ask_with</code> is the call, ready to fill in.</p>
        <pre class="cx-code" data-testid="agents-answer">{{ JSON.stringify(shown, null, 2) }}</pre>
      </template>
      <p v-else class="cx-muted">Search for something to see the exact answer an agent receives.</p>
    </section>
  </div>
</template>

<style scoped>
.search { margin: 10px 0; }
.search .form-control { flex: 1 1 200px; }
.hit { display: flex; flex-direction: column; gap: 2px; width: 100%; margin-top: 8px; padding: 9px 12px; border: 1px solid var(--color-border); border-radius: var(--radius-md); background: none; color: inherit; font: inherit; font-size: 13px; text-align: left; cursor: pointer; }
.hit.on { border-color: var(--color-primary); background: var(--color-primary-subtle); }
.hit:focus-visible { outline: none; box-shadow: var(--focus-ring); }
</style>
