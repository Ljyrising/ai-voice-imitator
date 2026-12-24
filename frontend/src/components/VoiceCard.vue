<script setup lang="ts">
import { computed } from 'vue'
import { ElMessage } from 'element-plus'
import { Check, Delete, EditPen, Headset, VideoPause, VideoPlay } from '@element-plus/icons-vue'
import type { Voice } from '@/types'
import { useVoicePreview } from '@/composables/useVoicePreview'
import { toneClass, voiceInitials } from '@/utils/colors'

const props = withDefaults(
  defineProps<{
    voice: Voice
    selected?: boolean
    selectable?: boolean
    compact?: boolean
    showManage?: boolean
  }>(),
  { selected: false, selectable: false, compact: false, showManage: false },
)

const emit = defineEmits<{
  (e: 'select', voice: Voice): void
  (e: 'edit', voice: Voice): void
  (e: 'delete', voice: Voice): void
}>()

const { playingId, toggle } = useVoicePreview()
const tone = computed(() => toneClass(`${props.voice.name}${props.voice.id}`))
const isPreset = computed(() => props.voice.type === 'preset')

async function onPreview() {
  const ok = await toggle(props.voice.id, props.voice.preview_url)
  if (!ok) ElMessage.error('参考音频试听失败，文件可能已被清理。')
}

function onSelect() {
  if (props.selectable) emit('select', props.voice)
}
</script>

<template>
  <div
    class="voice-card"
    :class="[tone, { 'is-selected': selected, 'is-selectable': selectable, 'is-compact': compact }]"
    :role="selectable ? 'button' : undefined"
    :tabindex="selectable ? 0 : undefined"
    :data-testid="`voice-card-${voice.name}`"
    :data-voice-id="voice.id"
    :data-voice-name="voice.name"
    @click="onSelect"
    @keydown.enter.prevent="onSelect"
    @keydown.space.prevent="onSelect"
  >
    <div class="voice-avatar" aria-hidden="true">
      <span class="voice-initials">{{ voiceInitials(voice.name) }}</span>
      <span class="voice-bars" :class="{ 'is-playing': playingId === voice.id }">
        <i v-for="n in 4" :key="n" :style="{ animationDelay: `${n * 0.11}s` }" />
      </span>
    </div>

    <div class="voice-content">
      <div class="voice-heading">
        <span class="voice-name">{{ voice.name }}</span>
        <span class="voice-kind" :class="isPreset ? 'is-preset' : 'is-cloned'">{{ isPreset ? '预设' : '克隆' }}</span>
        <span v-if="selected" class="voice-check"><el-icon><Check /></el-icon></span>
      </div>
      <p v-if="!compact" class="voice-desc">{{ voice.description }}</p>
      <div class="voice-meta">
        <span class="mono">{{ voice.sample_duration.toFixed(1) }}s</span>
        <span v-if="voice.scenario && !compact" class="voice-scenario">{{ voice.scenario }}</span>
        <span v-else-if="compact && !isPreset" class="voice-scenario">自定义音色</span>
      </div>
    </div>

    <div class="voice-actions">
      <button
        class="icon-btn voice-play"
        :class="{ 'is-active': playingId === voice.id }"
        type="button"
        :title="playingId === voice.id ? '停止试听' : '试听参考音频'"
        :aria-label="playingId === voice.id ? '停止试听' : '试听参考音频'"
        :data-testid="`voice-preview-${voice.name}`"
        @click.stop="onPreview"
      >
        <el-icon>
          <VideoPause v-if="playingId === voice.id" />
          <VideoPlay v-else />
        </el-icon>
      </button>
      <button
        v-if="showManage && !isPreset"
        class="icon-btn"
        type="button"
        title="编辑名称与参考文本"
        aria-label="编辑音色"
        :data-testid="`voice-edit-${voice.name}`"
        @click.stop="emit('edit', voice)"
      >
        <el-icon><EditPen /></el-icon>
      </button>
      <button
        v-if="showManage && !isPreset"
        class="icon-btn is-danger"
        type="button"
        title="删除音色及参考文件"
        aria-label="删除音色"
        :data-testid="`voice-delete-${voice.name}`"
        @click.stop="emit('delete', voice)"
      >
        <el-icon><Delete /></el-icon>
      </button>
    </div>
  </div>
</template>

<style scoped>
.voice-card {
  --tone: var(--accent);
  --tone-rgb: 245, 180, 92;
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 12px;
  border-radius: 14px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.025);
  transition: border-color 0.2s ease, background 0.2s ease, transform 0.2s ease, box-shadow 0.2s ease;
  min-width: 0;
}
.voice-card.is-selectable {
  cursor: pointer;
}
.voice-card.is-selectable:hover {
  border-color: rgba(var(--tone-rgb), 0.42);
  background: rgba(var(--tone-rgb), 0.055);
  transform: translateY(-1px);
}
.voice-card.is-selectable:focus-visible {
  outline: 2px solid var(--tone);
  outline-offset: 2px;
}
.voice-card.is-selected {
  border-color: rgba(var(--tone-rgb), 0.62);
  background: linear-gradient(160deg, rgba(var(--tone-rgb), 0.13), rgba(var(--tone-rgb), 0.045));
  box-shadow: 0 0 0 3px rgba(var(--tone-rgb), 0.09);
}
.voice-avatar {
  position: relative;
  flex-shrink: 0;
  width: 42px;
  height: 42px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(145deg, rgba(var(--tone-rgb), 0.26), rgba(var(--tone-rgb), 0.08));
  border: 1px solid rgba(var(--tone-rgb), 0.3);
  color: var(--tone);
  overflow: hidden;
}
.voice-initials {
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 700;
  line-height: 1;
  transform: translateY(-1px);
}
.voice-bars {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  background: rgba(11, 14, 21, 0.82);
  opacity: 0;
  transition: opacity 0.2s ease;
}
.voice-bars i {
  width: 2.5px;
  height: 14px;
  border-radius: 3px;
  background: var(--tone);
  transform-origin: center;
}
.voice-bars.is-playing {
  opacity: 1;
}
.voice-bars.is-playing i {
  animation: wave-bounce 0.6s ease-in-out infinite;
}
.voice-content {
  flex: 1;
  min-width: 0;
}
.voice-heading {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.voice-name {
  font-size: 13.5px;
  font-weight: 680;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.voice-kind {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: 5px;
  font-size: 10px;
  font-weight: 650;
  line-height: 1.55;
  letter-spacing: 0.04em;
}
.voice-kind.is-preset {
  color: var(--accent-strong);
  background: rgba(245, 180, 92, 0.13);
}
.voice-kind.is-cloned {
  color: #cfc1ff;
  background: rgba(181, 156, 255, 0.14);
}
.voice-check {
  margin-left: auto;
  color: var(--tone);
  font-size: 12px;
  display: inline-flex;
}
.voice-desc {
  margin: 4px 0 5px;
  font-size: 12px;
  line-height: 1.55;
  color: var(--muted);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.voice-meta {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 10.5px;
  color: var(--muted);
  min-width: 0;
}
.voice-meta .mono {
  color: var(--text-2);
  flex-shrink: 0;
}
.voice-scenario {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.voice-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
  margin-top: -2px;
  margin-right: -3px;
}
.voice-play {
  color: var(--tone);
  background: rgba(var(--tone-rgb), 0.08);
}
.voice-play:hover:not(:disabled) {
  background: rgba(var(--tone-rgb), 0.18);
  color: var(--tone);
}
.voice-play.is-active {
  background: rgba(var(--tone-rgb), 0.22);
  color: #fff;
}
.is-compact {
  padding: 10px;
  gap: 9px;
  border-radius: 13px;
}
.is-compact .voice-avatar {
  width: 36px;
  height: 36px;
  border-radius: 10px;
}
.is-compact .voice-initials {
  font-size: 16px;
}
.is-compact .voice-name {
  font-size: 13px;
}
.is-compact .voice-desc {
  display: none;
}
.is-compact .voice-meta {
  margin-top: 3px;
}
.is-compact .voice-actions {
  flex-direction: column;
  gap: 0;
}
.is-compact .icon-btn {
  width: 26px;
  height: 26px;
}
</style>
