<script setup lang="ts">
/** Every source registered on this server: where it reads, who uses it, how it is doing. */
import '@/assets/context-pages.css';
import { computed, onMounted, ref } from 'vue';
import SourceState from '@/components/context/SourceState.vue';
import { api } from '@/services/api';
import type { ServerSources } from '@/types/contextSources';
import { fuzzyMatch } from '@/utils/contextForm';
import { originText } from '@/utils/contextSources';
import { getErrorMessage } from '@/utils/errorMessage';
import { plural } from '@/utils/format';

const data = ref<ServerSources | null>(null);
const error = ref('');
const q = ref('');
const open = ref<string | null>(null);
const keyOf = (s: { entry_field: string; name: string }) => `${s.entry_field}:${s.name}`;
const shown = computed(() => (data.value?.sources ?? []).filter((s) => fuzzyMatch([s.label, s.name, s.description, s.origin?.label].join(' '), q.value)));

onMounted(async () => {
  try {
    data.value = await api.getServerSources();
  } catch (e) {
    error.value = getErrorMessage(e, 'The sources could not be read');
  }
});
</script>

<template>
  <section data-testid="admin-sources">
    <div class="cx-title head">
      <p class="cx-muted">What developers registered on this server. A context has to add a source before anyone can ask it.</p>
      <input v-if="data?.sources.length" v-model="q" type="search" class="form-control end" aria-label="Search sources" placeholder="Search sources" />
    </div>
    <p v-if="error" class="cx-error" role="alert">{{ error }}</p>
    <div v-else-if="!data" class="loading"></div>
    <template v-else>
      <div v-for="m in data.missing" :key="m.name" class="cx-note missing" data-testid="admin-source-missing">
        <b>“{{ m.name }}” is asked for but not registered.</b>
        Used by <template v-for="(u, i) in m.used_by" :key="u.context_id">{{ i ? ', ' : '' }}<RouterLink :to="{ name: 'context', params: { id: u.context_id }, query: { tab: 'sources' } }" class="cx-link">{{ u.context }}</RouterLink></template>.
      </div>
      <p v-if="!data.sources.length" class="cx-card cx-muted">None yet. They are passed to <code>create_mountable_app</code> as <code>table_providers</code> and <code>enrichment_providers</code>.</p>
      <div v-else class="cx-card cx-scroll">
        <table class="cx-table">
          <thead><tr><th>Source</th><th>What it does</th><th>Used by</th><th>State</th></tr></thead>
          <tbody>
            <template v-for="s in shown" :key="keyOf(s)">
              <tr :data-testid="`admin-source-${s.name}`">
                <td><b>{{ s.label }}</b><p class="cx-muted">{{ s.name }}{{ s.origin ? ` · ${originText(s.origin)}` : '' }}</p></td>
                <td>{{ s.entry_field === 'table_provider' ? 'Answers with a table' : 'Adds values' }}</td>
                <td><button v-if="s.used_by.length" type="button" class="cx-link" :aria-expanded="open === keyOf(s)" @click="open = open === keyOf(s) ? null : keyOf(s)">{{ plural(s.used_by.length, 'context') }}</button><span v-else class="cx-muted">no context</span></td>
                <td><SourceState :source="s" detail /></td>
              </tr>
              <tr v-for="u in open === keyOf(s) ? s.used_by : []" :key="u.context_id + u.source" class="use">
                <td colspan="2"><RouterLink :to="{ name: 'context', params: { id: u.context_id }, query: { tab: 'sources' } }" class="cx-link">{{ u.context }}</RouterLink><span class="cx-muted"> as {{ u.source }}</span></td>
                <td class="cx-muted">{{ u.owner_email }}</td>
                <td><SourceState :source="u" /></td>
              </tr>
            </template>
          </tbody>
        </table>
        <p v-if="!shown.length" class="cx-muted">No source matches.</p>
      </div>
    </template>
  </section>
</template>

<style scoped>
.head { align-items: center; margin-bottom: 12px; }
.head p { flex: 1 1 300px; }
.head input { max-width: 260px; }
.missing { margin-bottom: 10px; }
.use td { background: var(--color-bg-subtle); }
.use td:first-child { padding-left: 24px; }
</style>
