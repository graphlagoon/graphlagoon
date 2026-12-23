<script setup lang="ts">
/**
 * MCP over OAuth consent (docs/guide/agents-mcp-oauth.md): an MCP client asks
 * to act for the signed-in person. Approving sends the browser back to the
 * client with a code it trades for an agent token; declining tells it so.
 */
import { computed, onMounted, ref } from 'vue';
import { useRoute } from 'vue-router';
import { api } from '@/services/api';
import { extractErrorDetails } from '@/utils/errorMessage';
import { consentErrorText, registrationNote } from '@/utils/oauthConsent';
import type { OAuthConsentRequest } from '@/types/admin';

const route = useRoute();
const requestId = computed(() => String(route.query.request ?? ''));
const request = ref<OAuthConsentRequest | null>(null);
const error = ref<string | null>(null);
const busy = ref(false);
const loading = ref(true);
/** What this agent is called on the cases; two agents with one name cannot be told apart there. */
const name = ref('');
const taken = computed(() => (request.value?.agent_names?.in_use ?? []).some((n) => n.toLowerCase() === name.value.trim().toLowerCase()));

function fail(e: unknown, fallback: string) {
  const details = extractErrorDetails(e, fallback);
  error.value = consentErrorText(details.code, details.message);
}

onMounted(async () => {
  try {
    if (!requestId.value) throw new Error('This page needs a connection request.');
    request.value = await api.getOAuthRequest(requestId.value);
    name.value = request.value.agent_names?.suggested ?? request.value.client_label;
  } catch (e) {
    fail(e, 'Failed to load the request');
  } finally {
    loading.value = false;
  }
});

async function answer(approve: boolean) {
  busy.value = true;
  try {
    const { redirect_to } = await api.answerOAuthRequest(requestId.value, approve, approve ? name.value.trim() : undefined);
    window.location.assign(redirect_to);
  } catch (e) {
    fail(e, approve ? 'Failed to approve' : 'Failed to decline');
    busy.value = false;
  }
}
</script>

<template>
  <div class="consent">
    <div class="card" data-testid="oauth-consent">
      <p v-if="loading" class="muted">Loading…</p>
      <p v-else-if="error" class="error" role="alert" data-testid="oauth-consent-error">{{ error }}</p>
      <template v-else-if="request">
        <h1>Connect <span data-testid="oauth-client">{{ request.client_label }}</span>?</h1>
        <p>
          It will act as you, through MCP: it reads and works on the cases you can read, with your
          permissions, and every change carries its name. It cannot share, delete, export or review decisions.
        </p>
        <p
          class="note"
          :class="request.registration === 'dcr' ? 'warn' : ''"
          data-testid="oauth-registration"
        >
          {{ registrationNote(request) }}
        </p>
        <label class="name">
          Name of this agent on your cases
          <input v-model="name" class="form-control" maxlength="100" data-testid="oauth-agent-name" @keydown.enter.prevent="answer(true)" />
        </label>
        <p v-if="taken" class="note warn" data-testid="oauth-name-taken">
          You already have an agent called “{{ name.trim() }}”. Keep the name if this is the same agent coming back;
          for another one, choose a name that says its job, such as “reviewer”.
        </p>
        <p v-else class="muted">Other agents and people address it by this name. It cannot be changed later.</p>
        <p class="muted">
          After you answer, your browser returns to <code>{{ request.redirect_host }}</code>. You can disconnect
          it any time on the Agents page.
        </p>
        <div class="actions">
          <button class="btn btn-outline" :disabled="busy" data-testid="oauth-deny" @click="answer(false)">
            Decline
          </button>
          <button class="btn btn-primary" :disabled="busy" data-testid="oauth-approve" @click="answer(true)">
            Allow
          </button>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.consent {
  display: flex;
  justify-content: center;
  padding: 48px 16px;
}

.card {
  max-width: 520px;
  width: 100%;
  padding: 20px 24px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  background: var(--color-surface);
}

h1 {
  margin: 0 0 12px;
  font-size: 18px;
}

.name {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 12px 0 4px;
  font-weight: 600;
}

.note {
  padding: 8px 10px;
  border-radius: var(--radius-md);
  background: var(--color-surface-alt, rgba(0, 0, 0, 0.03));
}

.note.warn {
  color: var(--color-warning-text, #8a5a00);
  background: var(--color-warning-bg, #fff5e0);
}

.muted {
  font-size: 12px;
  color: var(--text-muted);
}

.error {
  color: var(--color-error);
}

.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}
</style>
