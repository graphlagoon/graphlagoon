<script setup lang="ts">
/** Who did it: an agent with its name and the person it acts for, or a person ("you" for yourself). */
import { Bot, User } from 'lucide-vue-next';
import { useAuthStore } from '@/stores/auth';
import { personLabel } from '@/utils/caseAuthor';
import type { MessageAuthor } from '@/types/caseTeam';

/** `named`: e-mails, never "you": for a page someone else will read. */
const props = defineProps<{ author: MessageAuthor; short?: boolean; named?: boolean; /** Next to an avatar: no icon. */ plain?: boolean }>();
const auth = useAuthStore();
const person = (email: string) => (props.named ? email : personLabel(email, auth.email));
</script>

<template>
  <span class="ct-author" :class="author.author_kind" :title="author.author_email">
    <Bot v-if="author.author_kind === 'agent' && !plain" :size="13" aria-label="agent" /><User v-else-if="!plain" :size="13" aria-hidden="true" />
    <template v-if="author.author_kind === 'agent'">{{ author.agent_name || 'agent' }} <small v-if="!short">for {{ person(author.author_email) }}</small></template>
    <template v-else>{{ person(author.author_email) }}</template>
  </span>
</template>
