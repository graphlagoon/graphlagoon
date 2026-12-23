<script setup lang="ts">
/** A position in words and an icon: color is never the only sign. */
import { Check, X } from 'lucide-vue-next';
import type { Stance } from '@/types/caseTeam';

defineProps<{ stance: Stance; label?: string }>();
</script>

<template>
  <span class="ct-tag" :class="stance"><Check v-if="stance === 'agree'" :size="12" aria-hidden="true" /><X v-else :size="12" aria-hidden="true" />{{ label ?? (stance === 'agree' ? 'agrees' : 'disagrees') }}</span>
</template>
