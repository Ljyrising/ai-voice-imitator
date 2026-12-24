<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ArrowDown,
  ArrowUp,
  CircleCloseFilled,
  CopyDocument,
  Delete,
  RefreshRight,
  VideoPause,
  VideoPlay,
  WarningFilled,
} from '@element-plus/icons-vue'
import type { FitAdvisory, Segment, Voice } from '@/types'
import { errorMessage } from '@/api/client'
import { useProjectStore } from '@/stores/project'
import { formatRange, formatTime, parseTime } from '@/utils/time'
import { toneClass } from '@/utils/colors'
import { waitForSaves } from '@/utils/saveQueue'
import StatusBadge from './StatusBadge.vue'

const props = defineProps<{
  segment: Segment
  index: number
  total: number
  selected: boolean
  playing: boolean
  previewing: boolean
  voice: Voice | null
  advisory: FitAdvisory | null
  busy: boolean
}>()

const store = useProjectStore()

const speakerDraft = ref(props.segment.speaker_name)
const textDraft = ref(props.segment.text)
const startDraft = ref(formatTime(props.segment.start_time))
const endDraft = ref(formatTime(props.segment.end_time))
const dirty = reactive({ speaker: false, text: false, time: false })
const savingCount = ref(0)

let textTimer: ReturnType<typeof setTimeout> | null = null
let speakerTimer: ReturnType<typeof setTimeout> | null = null
let timeTimer: ReturnType<typeof setTimeout> | null = null

const saving = computed(() => savingCount.value > 0)
const tone = computed(() => toneClass(props.segment.speaker_name || '旁白'))
const meta = computed<Record<string, any> | null>(() => (props.segment.generation_meta as Record<string, any> | null) ?? null)
const isMock = computed(() => meta.value?.mode === 'mock')
const errorSeconds = computed(() => (props.segment.actual_duration ?? props.segment.end_time - props.segment.start_time) - (props.segment.end_time - props.segment.start_time))
const canGenerate = computed(() => !props.busy)

const parsedStart = computed(() => parseTime(startDraft.value))
const parsedEnd = computed(() => parseTime(endDraft.value))

const timeError = computed<string | null>(() => {
  if (parsedStart.value === null || parsedEnd.value === null) {
    return '时间格式应为 mm:ss.SSS 或秒数，例如 00:02.000'
  }
  if (parsedEnd.value <= parsedStart.value + 1e-6) {
    return '结束时间必须晚于开始时间'
  }
  for (const other of store.segments) {
    if (other.id === props.segment.id) continue
    if (other.start_time < parsedEnd.value - 1e-3 && other.end_time > parsedStart.value + 1e-3) {
      return `与「${other.speaker_name}」的片段（${formatTime(other.start_time)}–${formatTime(other.end_time)}）重叠`
    }
  }
  return null
})

watch(
  () => [formatTime(props.segment.start_time), formatTime(props.segment.end_time)] as const,
  ([start, end]) => {
    if (!dirty.time) {
      startDraft.value = start
      endDraft.value = end
    }
  },
)

watch(
  () => props.segment.id,
  () => {
    clearTimers()
    speakerDraft.value = props.segment.speaker_name
    textDraft.value = props.segment.text
    startDraft.value = formatTime(props.segment.start_time)
    endDraft.value = formatTime(props.segment.end_time)
    dirty.speaker = false
    dirty.text = false
    dirty.time = false
    savingCount.value = 0
  },
)

function clearTimers() {
  if (textTimer) clearTimeout(textTimer)
  if (speakerTimer) clearTimeout(speakerTimer)
  if (timeTimer) clearTimeout(timeTimer)
  textTimer = null
  speakerTimer = null
  timeTimer = null
}

onBeforeUnmount(() => {
  clearTimers()
  // Persist a pending debounced edit when the card is unmounted (e.g. navigating away).
  if (dirty.text) void commitText()
  if (dirty.speaker) void commitSpeaker()
  if (dirty.time && !timeError.value) void commitTimes()
})

async function persist(patch: Parameters<typeof store.updateSegment>[1]): Promise<boolean> {
  savingCount.value += 1
  try {
    await store.updateSegment(props.segment.id, patch)
    return true
  } catch (err) {
    ElMessage.error(errorMessage(err))
    return false
  } finally {
    savingCount.value -= 1
  }
}

// ------------------------------------------------------------------ text
function scheduleText() {
  if (textTimer) clearTimeout(textTimer)
  textTimer = setTimeout(() => void commitText(), 850)
}

function onTextInput() {
  dirty.text = true
  scheduleText()
}

async function commitText() {
  if (textTimer) clearTimeout(textTimer)
  textTimer = null
  if (!dirty.text || props.busy) return
  const value = textDraft.value.trim()
  if (!value) {
    ElMessage.warning('台词不能为空')
    textDraft.value = props.segment.text
    dirty.text = false
    return
  }
  if (value.length > 2000) {
    ElMessage.warning('台词不能超过 2000 个字符')
    return
  }
  if (value === props.segment.text) {
    textDraft.value = value
    dirty.text = false
    return
  }
  const ok = await persist({ text: value })
  if (ok) {
    if (textDraft.value.trim() === value) {
      dirty.text = false
      textDraft.value = value
    } else {
      scheduleText()
    }
  } else {
    textDraft.value = props.segment.text
    dirty.text = false
  }
}

// ------------------------------------------------------------------ speaker
function scheduleSpeaker() {
  if (speakerTimer) clearTimeout(speakerTimer)
  speakerTimer = setTimeout(() => void commitSpeaker(), 700)
}

function onSpeakerInput() {
  dirty.speaker = true
  scheduleSpeaker()
}

async function commitSpeaker() {
  if (speakerTimer) clearTimeout(speakerTimer)
  speakerTimer = null
  if (!dirty.speaker || props.busy) return
  const value = speakerDraft.value.trim() || '旁白'
  if (value === props.segment.speaker_name) {
    speakerDraft.value = value
    dirty.speaker = false
    return
  }
  const ok = await persist({ speaker_name: value })
  if (ok) {
    speakerDraft.value = value
    dirty.speaker = false
  } else {
    speakerDraft.value = props.segment.speaker_name
    dirty.speaker = false
  }
}

// ------------------------------------------------------------------ timing
function resetTimes() {
  if (timeTimer) clearTimeout(timeTimer)
  timeTimer = null
  startDraft.value = formatTime(props.segment.start_time)
  endDraft.value = formatTime(props.segment.end_time)
  dirty.time = false
}

function onTimeInput() {
  dirty.time = true
  if (timeTimer) clearTimeout(timeTimer)
  timeTimer = null
  if (!timeError.value) {
    timeTimer = setTimeout(() => void commitTimes(), 650)
  }
}

async function commitTimes() {
  if (timeTimer) clearTimeout(timeTimer)
  timeTimer = null
  if (!dirty.time || props.busy) return
  const start = parsedStart.value
  const end = parsedEnd.value
  if (start === null || end === null || timeError.value) return
  if (Math.abs(start - props.segment.start_time) < 1e-6 && Math.abs(end - props.segment.end_time) < 1e-6) {
    dirty.time = false
    return
  }
  const ok = await persist({ start_time: start, end_time: end })
  if (ok) {
    dirty.time = false
  } else {
    resetTimes()
  }
}

// ------------------------------------------------------------------ actions
async function onPreview() {
  await store.toggleClipPreview(props.segment)
}

async function onGenerate() {
  await waitForSaves()
  if (props.busy) return
  try {
    await store.generateSegment(props.segment.id)
  } catch (err) {
    ElMessage.error(errorMessage(err, '无法启动片段生成'))
  }
}

async function onMove(direction: -1 | 1) {
  await waitForSaves()
  try {
    await store.moveSegment(props.segment.id, direction)
  } catch (err) {
    ElMessage.error(errorMessage(err, '移动片段失败'))
  }
}

async function onDuplicate() {
  await waitForSaves()
  try {
    await store.duplicateSegment(props.segment.id)
  } catch (err) {
    ElMessage.error(errorMessage(err, '复制片段失败'))
  }
}

async function onDelete() {
  try {
    await ElMessageBox.confirm(
      `确定删除第 ${props.index + 1} 段「${props.segment.speaker_name}」吗？该片段的生成音频也会一并清理。`,
      '删除片段',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消', confirmButtonClass: 'el-button--danger' },
    )
  } catch {
    return
  }
  await waitForSaves()
  try {
    await store.deleteSegment(props.segment.id)
  } catch (err) {
    ElMessage.error(errorMessage(err, '删除片段失败'))
  }
}
</script>

<template>
  <article
    class="segment-card"
    :class="[tone, { 'is-selected': selected, 'is-playing': playing, 'is-busy': busy }]"
    :data-testid="`segment-card-${index}`"
    :data-segment-id="segment.id"
    :data-segment-status="segment.status"
    @click="store.selectSegment(segment.id)"
  >
    <div class="seg-rail" aria-hidden="true">
      <span class="seg-index mono">{{ String(index + 1).padStart(2, '0') }}</span>
      <span class="seg-rail-line" />
    </div>

    <div class="seg-main">
      <header class="seg-head">
        <div class="seg-head-left">
          <span class="speaker-dot" />
          <span class="seg-speaker">{{ segment.speaker_name }}</span>
          <span class="seg-time mono">{{ formatRange(segment.start_time, segment.end_time) }}</span>
        </div>
        <div class="seg-head-right">
          <span v-if="playing" class="playing-tag"><i /><i /><i />播放中</span>
          <span v-if="saving" class="saving-tag">保存中…</span>
          <StatusBadge :status="segment.status" />
        </div>
      </header>

      <template v-if="selected">
        <div class="seg-edit">
          <div class="seg-row">
            <label class="mini-label">角色</label>
            <el-input
              v-model="speakerDraft"
              size="small"
              class="speaker-input"
              placeholder="角色名"
              maxlength="60"
              :disabled="busy"
              data-testid="segment-speaker-input"
              @input="onSpeakerInput"
              @blur="commitSpeaker"
              @click.stop
            />
            <span class="seg-voice-chip" :class="toneClass(voice?.name || 'none')">
              {{ voice ? voice.name : '未选择音色' }}
            </span>
          </div>

          <el-input
            v-model="textDraft"
            type="textarea"
            :rows="3"
            resize="none"
            placeholder="输入台词…"
            maxlength="2000"
            :disabled="busy"
            data-testid="segment-text-input"
            @input="onTextInput"
            @blur="commitText"
            @click.stop
          />

          <div class="seg-row time-row">
            <label class="mini-label">开始</label>
            <el-input
              v-model="startDraft"
              size="small"
              class="time-input mono"
              placeholder="00:00.000"
              :disabled="busy"
              data-testid="segment-start-input"
              @input="onTimeInput"
              @blur="commitTimes"
              @click.stop
            />
            <span class="time-arrow">→</span>
            <label class="mini-label">结束</label>
            <el-input
              v-model="endDraft"
              size="small"
              class="time-input mono"
              placeholder="00:02.000"
              :disabled="busy"
              data-testid="segment-end-input"
              @input="onTimeInput"
              @blur="commitTimes"
              @click.stop
            />
          </div>

          <div v-if="timeError" class="time-error" data-testid="segment-time-error">
            <el-icon><WarningFilled /></el-icon>
            <span>{{ timeError }}</span>
            <button type="button" class="link-btn" @click.stop="resetTimes">还原</button>
          </div>

          <div v-if="advisory && !advisory.feasible && advisory.message" class="fit-warning" data-testid="segment-fit-advisory">
            <el-icon><WarningFilled /></el-icon>
            <span>{{ advisory.message }}</span>
          </div>

          <div v-if="segment.status === 'failed' && segment.error_message" class="seg-error" data-testid="segment-error">
            <el-icon><CircleCloseFilled /></el-icon>
            <span>{{ segment.error_message }}</span>
          </div>

          <div v-if="segment.status === 'ready' && segment.actual_duration !== null" class="seg-result">
            <span class="ok-dot" />
            <span>实际时长 <b class="mono">{{ segment.actual_duration.toFixed(3) }}s</b></span>
            <span class="muted">目标 {{ (segment.end_time - segment.start_time).toFixed(3) }}s</span>
            <span class="muted">误差 {{ errorSeconds >= 0 ? '+' : '' }}{{ errorSeconds.toFixed(3) }}s</span>
            <span v-if="isMock" class="chip chip-warn">Mock 测试音</span>
            <span v-if="meta?.cache_hit" class="chip">缓存命中</span>
          </div>
          <div v-else-if="segment.status === 'stale'" class="seg-hint">
            台词、音色或时间已修改，需要重新生成该片段。
          </div>
          <div v-else-if="segment.status === 'cancelled'" class="seg-hint">上次生成已取消，可重新生成。</div>
        </div>
      </template>

      <template v-else>
        <p class="seg-text-preview">{{ segment.text }}</p>
        <div v-if="segment.status === 'failed' && segment.error_message" class="seg-error is-compact">
          <el-icon><CircleCloseFilled /></el-icon>
          <span>{{ segment.error_message }}</span>
        </div>
      </template>

      <footer class="seg-foot">
        <div class="seg-foot-left">
          <template v-if="selected">
            <button
              class="btn-ghost btn-small"
              :class="{ 'is-accent': previewing }"
              type="button"
              :disabled="segment.status !== 'ready' || !segment.audio_url || busy"
              data-testid="segment-preview-btn"
              @click.stop="onPreview"
            >
              <el-icon>
                <VideoPause v-if="previewing" />
                <VideoPlay v-else />
              </el-icon>
              {{ previewing ? '停止试听' : '试听片段' }}
            </button>
            <button
              class="btn-ghost btn-small is-accent"
              type="button"
              :disabled="!canGenerate"
              data-testid="segment-generate-btn"
              @click.stop="onGenerate"
            >
              <el-icon :class="{ spin: saving || segment.status === 'queued' || segment.status === 'generating' }">
                <RefreshRight />
              </el-icon>
              {{ segment.status === 'ready' || segment.status === 'stale' ? '重新生成此段' : '生成此段' }}
            </button>
          </template>
          <span v-else class="seg-meta-hint">
            {{ voice ? voice.name : '未选择音色' }}
            <template v-if="segment.status === 'ready' && segment.actual_duration !== null">
              · 实际 {{ segment.actual_duration.toFixed(2) }}s
            </template>
          </span>
        </div>
        <div class="seg-tools">
          <button
            class="icon-btn"
            type="button"
            title="上移（同步调整时间槽位）"
            aria-label="上移片段"
            :disabled="busy || index === 0"
            data-testid="segment-move-up"
            @click.stop="onMove(-1)"
          >
            <el-icon><ArrowUp /></el-icon>
          </button>
          <button
            class="icon-btn"
            type="button"
            title="下移（同步调整时间槽位）"
            aria-label="下移片段"
            :disabled="busy || index === total - 1"
            data-testid="segment-move-down"
            @click.stop="onMove(1)"
          >
            <el-icon><ArrowDown /></el-icon>
          </button>
          <button class="icon-btn" type="button" title="复制片段" aria-label="复制片段" :disabled="busy" data-testid="segment-duplicate" @click.stop="onDuplicate">
            <el-icon><CopyDocument /></el-icon>
          </button>
          <button class="icon-btn is-danger" type="button" title="删除片段" aria-label="删除片段" :disabled="busy" data-testid="segment-delete" @click.stop="onDelete">
            <el-icon><Delete /></el-icon>
          </button>
        </div>
      </footer>
    </div>
  </article>
</template>

<style scoped>
.segment-card {
  --tone: var(--accent);
  --tone-rgb: 245, 180, 92;
  position: relative;
  display: flex;
  gap: 12px;
  padding: 14px 14px 12px 10px;
  border-radius: 16px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.022);
  transition: border-color 0.2s ease, background 0.2s ease, box-shadow 0.2s ease;
  cursor: pointer;
}
.segment-card:hover {
  border-color: rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.035);
}
.segment-card.is-selected {
  border-color: rgba(var(--tone-rgb), 0.46);
  background: linear-gradient(160deg, rgba(var(--tone-rgb), 0.085), rgba(255, 255, 255, 0.02) 62%);
  box-shadow: 0 0 0 3px rgba(var(--tone-rgb), 0.07), 0 14px 34px rgba(0, 0, 0, 0.2);
}
.segment-card.is-playing {
  border-color: rgba(var(--tone-rgb), 0.8);
  box-shadow: 0 0 0 3px rgba(var(--tone-rgb), 0.13), 0 0 32px rgba(var(--tone-rgb), 0.1);
}
.segment-card.is-busy {
  cursor: default;
}

.seg-rail {
  flex-shrink: 0;
  width: 34px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding-top: 2px;
}
.seg-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 24px;
  border-radius: 8px;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: var(--tone);
  background: rgba(var(--tone-rgb), 0.12);
  border: 1px solid rgba(var(--tone-rgb), 0.2);
}
.seg-rail-line {
  flex: 1;
  width: 1px;
  min-height: 14px;
  background: linear-gradient(180deg, rgba(var(--tone-rgb), 0.28), transparent);
}

.seg-main {
  flex: 1;
  min-width: 0;
}
.seg-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 7px;
}
.seg-head-left,
.seg-head-right {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.speaker-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--tone);
  box-shadow: 0 0 0 3px rgba(var(--tone-rgb), 0.14);
  flex-shrink: 0;
}
.seg-speaker {
  font-size: 13px;
  font-weight: 680;
  color: var(--text);
  max-width: 130px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.seg-time {
  font-size: 11px;
  color: var(--text-2);
  letter-spacing: -0.01em;
  white-space: nowrap;
}
.playing-tag {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  font-size: 10.5px;
  font-weight: 650;
  color: var(--tone);
  padding: 1px 7px 1px 5px;
  border-radius: 999px;
  background: rgba(var(--tone-rgb), 0.12);
}
.playing-tag i {
  width: 2.5px;
  height: 9px;
  border-radius: 2px;
  background: var(--tone);
  animation: wave-bounce 0.65s ease-in-out infinite;
}
.playing-tag i:nth-child(2) {
  animation-delay: 0.12s;
}
.playing-tag i:nth-child(3) {
  animation-delay: 0.24s;
  margin-right: 4px;
}
.saving-tag {
  font-size: 10.5px;
  color: var(--muted);
}

.seg-text-preview {
  margin: 0 0 8px;
  font-size: 13px;
  line-height: 1.65;
  color: var(--text-2);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
}
.seg-edit {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 10px;
}
.seg-row {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.mini-label {
  flex-shrink: 0;
  font-size: 11px;
  font-weight: 600;
  color: var(--muted);
  letter-spacing: 0.03em;
}
.speaker-input {
  width: 110px;
  flex-shrink: 0;
}
.seg-voice-chip {
  --tone: var(--muted);
  margin-left: auto;
  flex-shrink: 0;
  font-size: 11px;
  font-weight: 600;
  color: var(--tone);
  padding: 2px 8px;
  border-radius: 999px;
  background: rgba(var(--tone-rgb, 136, 146, 166), 0.1);
  border: 1px solid rgba(var(--tone-rgb, 136, 146, 166), 0.2);
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.seg-edit :deep(.el-textarea__inner) {
  font-size: 13.5px;
  background-color: rgba(6, 9, 15, 0.55) !important;
}
.time-input {
  width: 106px;
  flex-shrink: 0;
}
.time-input :deep(.el-input__inner) {
  font-size: 12px;
  padding: 0 4px;
}
.time-row {
  flex-wrap: wrap;
}
.time-arrow {
  color: var(--muted);
  font-size: 12px;
}
.time-error,
.seg-error,
.fit-warning {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 12px;
  line-height: 1.55;
  border-radius: 10px;
  padding: 7px 9px;
}
.time-error {
  color: #ffc38a;
  background: rgba(245, 180, 92, 0.09);
  border: 1px solid rgba(245, 180, 92, 0.2);
}
.time-error .el-icon,
.fit-warning .el-icon {
  margin-top: 2px;
  flex-shrink: 0;
}
.time-error .link-btn {
  margin-left: auto;
  flex-shrink: 0;
  color: #ffd7a8;
}
.seg-error {
  color: #ffb4b4;
  background: rgba(255, 120, 120, 0.09);
  border: 1px solid rgba(255, 120, 120, 0.22);
  word-break: break-word;
}
.seg-error .el-icon {
  margin-top: 2px;
  flex-shrink: 0;
}
.seg-error.is-compact {
  margin-bottom: 8px;
  font-size: 11.5px;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.fit-warning {
  color: #ffd3a1;
  background: rgba(245, 180, 92, 0.08);
  border: 1px solid rgba(245, 180, 92, 0.2);
}
.seg-result {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 9px;
  font-size: 11.5px;
  color: var(--text-2);
  padding: 7px 9px;
  border-radius: 10px;
  background: rgba(89, 214, 195, 0.055);
  border: 1px solid rgba(89, 214, 195, 0.14);
}
.seg-result b {
  color: var(--text);
  font-weight: 600;
}
.ok-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--teal);
  box-shadow: 0 0 0 3px rgba(89, 214, 195, 0.14);
}
.seg-hint {
  font-size: 11.5px;
  color: var(--muted);
  padding: 6px 9px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px dashed var(--line);
}

.seg-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 30px;
}
.seg-foot-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}
.seg-meta-hint {
  font-size: 11px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.seg-tools {
  display: flex;
  align-items: center;
  gap: 1px;
  flex-shrink: 0;
}
.seg-tools .icon-btn {
  width: 27px;
  height: 27px;
}

@media (max-width: 520px) {
  .seg-rail {
    width: 26px;
  }
  .segment-card {
    padding: 12px 10px 10px 6px;
    gap: 7px;
  }
  .speaker-input {
    width: 92px;
  }
  .time-input {
    width: 96px;
  }
  .seg-voice-chip {
    max-width: 110px;
  }
}
</style>
