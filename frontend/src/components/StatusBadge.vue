<script setup lang="ts">
import { computed } from 'vue'
import { JOB_STATUS_LABELS, SEGMENT_STATUS_LABELS } from '@/constants'

const props = defineProps<{
  status: string
  kind?: 'segment' | 'job'
}>()

const label = computed(() =>
  props.kind === 'job' ? JOB_STATUS_LABELS[props.status] ?? props.status : SEGMENT_STATUS_LABELS[props.status] ?? props.status,
)

const tone = computed(() => {
  switch (props.status) {
    case 'ready':
    case 'completed':
      return 'ok'
    case 'failed':
      return 'danger'
    case 'stale':
    case 'cancelled':
      return 'warn'
    case 'queued':
    case 'generating':
    case 'preprocessing':
    case 'mixing':
      return 'accent'
    default:
      return 'neutral'
  }
})

const animated = computed(() => ['queued', 'generating', 'preprocessing', 'mixing'].includes(props.status))
</script>

<template>
  <span class="status-badge" :class="[`tone-${tone}`, { 'is-animated': animated }]" :data-testid="`status-${status}`">
    <i class="status-badge-dot" />
    {{ label }}
  </span>
</template>

<style scoped>
.status-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 650;
  line-height: 1.55;
  white-space: nowrap;
  border: 1px solid transparent;
}
.status-badge-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}
.status-badge.tone-neutral {
  color: var(--muted);
  background: rgba(255, 255, 255, 0.045);
  border-color: var(--line);
}
.status-badge.tone-ok {
  color: var(--teal);
  background: rgba(89, 214, 195, 0.1);
  border-color: rgba(89, 214, 195, 0.24);
}
.status-badge.tone-danger {
  color: #ffa2a2;
  background: rgba(255, 120, 120, 0.11);
  border-color: rgba(255, 120, 120, 0.28);
}
.status-badge.tone-warn {
  color: var(--accent-strong);
  background: rgba(245, 180, 92, 0.1);
  border-color: rgba(245, 180, 92, 0.26);
}
.status-badge.tone-accent {
  color: var(--sky);
  background: rgba(108, 198, 255, 0.1);
  border-color: rgba(108, 198, 255, 0.26);
}
.status-badge.is-animated .status-badge-dot {
  animation: pulse-dot 1.1s ease-in-out infinite;
}
</style>
