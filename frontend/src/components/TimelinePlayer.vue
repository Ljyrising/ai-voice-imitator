<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import WaveSurfer from 'wavesurfer.js'
import {
  DArrowLeft,
  DArrowRight,
  Headset,
  Loading,
  Refresh,
  VideoPause,
  VideoPlay,
  WarningFilled,
} from '@element-plus/icons-vue'
import { useProjectStore } from '@/stores/project'
import { formatClock, formatTime, clamp } from '@/utils/time'
import { blockGeometry, getActiveSegmentId } from '@/utils/timeline'
import { toneClass } from '@/utils/colors'

const store = useProjectStore()

const waveEl = ref<HTMLDivElement | null>(null)
const wsReady = ref(false)
const wsLoading = ref(false)
const wsError = ref<string | null>(null)
const currentTime = ref(0)
const duration = ref(0)
const isPlaying = ref(false)
const rate = ref(1)
const rates = [0.75, 1, 1.25, 1.5, 2]
let ws: WaveSurfer | null = null
let activeUrl: string | null = null

const totalDuration = computed(() => Math.max(store.project?.total_duration ?? 0, ...store.segments.map((s) => s.end_time), 0.1))
const hasMix = computed(() => !!store.project?.latest_mix_url)
const hasSegments = computed(() => store.segments.length > 0)

const blocks = computed(() =>
  store.timelineSegments.map((seg, idx) => ({
    ...seg,
    orderIndex: store.orderedSegments.findIndex((s) => s.id === seg.id) + 1 || idx + 1,
    tone: toneClass(seg.speaker_name || '旁白'),
    geometry: blockGeometry(seg.start_time, seg.end_time, totalDuration.value),
  })),
)

const rulerTicks = computed(() => {
  const total = totalDuration.value
  const candidates = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300]
  const step = candidates.find((c) => total / c <= 9) ?? 600
  const ticks: Array<{ left: string; label: string }> = []
  for (let t = 0; t <= total + 1e-6; t += step) {
    ticks.push({ left: `${(t / total) * 100}%`, label: formatClock(t) })
  }
  return ticks
})

const elapsedDisplay = computed(() => formatClock(currentTime.value))
const totalDisplay = computed(() => formatClock(duration.value || totalDuration.value))
const progressPercent = computed(() => {
  const d = duration.value || totalDuration.value
  return d > 0 ? clamp((currentTime.value / d) * 100, 0, 100) : 0
})
const readySummary = computed(() => `${store.project?.ready_count ?? 0}/${store.segments.length} 段已生成`)
const validity = computed(() => {
  const issues = store.validationIssues
  if (!store.validation) return null
  return { ok: issues.length === 0, text: issues.length === 0 ? '时间轴正常' : `${issues.length} 个时间轴问题` }
})

// ------------------------------------------------------------------ waveform lifecycle
function loadCurrentMix(force = false) {
  if (!ws) return
  const url = store.project?.latest_mix_url ?? null
  if (!force && url === activeUrl) return
  activeUrl = url
  wsError.value = null
  wsReady.value = false
  wsLoading.value = false
  currentTime.value = 0
  isPlaying.value = false
  duration.value = 0
  if (!url) {
    try {
      ws.empty()
    } catch {
      /* older WaveSurfer builds may not expose empty(); the overlay hides the canvas anyway */
    }
    return
  }
  wsLoading.value = true
  ws.load(url).catch(() => {
    wsLoading.value = false
    wsError.value = '混音加载失败，请重新生成或点击重试。'
  })
}

function reloadMix() {
  loadCurrentMix(true)
}

onMounted(() => {
  if (!waveEl.value) return
  ws = WaveSurfer.create({
    container: waveEl.value,
    height: 78,
    waveColor: 'rgba(157, 170, 193, 0.32)',
    progressColor: '#f5b45c',
    cursorColor: '#fff4e2',
    cursorWidth: 2,
    barWidth: 2,
    barGap: 2,
    barRadius: 2,
    normalize: true,
    dragToSeek: true,
    interact: true,
  })
  ws.on('ready', () => {
    if (!ws) return
    wsReady.value = true
    wsLoading.value = false
    wsError.value = null
    duration.value = ws.getDuration() || totalDuration.value
    currentTime.value = 0
    ws.setPlaybackRate(rate.value)
  })
  ws.on('loading', (percent: number) => {
    wsLoading.value = percent > 0 && percent < 100
  })
  ws.on('timeupdate', (time: number) => {
    currentTime.value = time
    if (isPlaying.value && !store.previewingSegmentId) {
      const active = getActiveSegmentId(
        store.timelineSegments.map((s) => ({ id: s.id, start: s.start_time, end: s.end_time, sort_order: s.sort_order })),
        time,
      )
      store.setPlayingSegment(active)
    }
  })
  ws.on('play', () => {
    isPlaying.value = true
    wsError.value = null
  })
  ws.on('pause', () => {
    isPlaying.value = false
    if (!store.previewingSegmentId) store.setPlayingSegment(null)
  })
  ws.on('finish', () => {
    isPlaying.value = false
    currentTime.value = duration.value
    if (!store.previewingSegmentId) store.setPlayingSegment(null)
  })
  ws.on('error', () => {
    wsLoading.value = false
    if (activeUrl) wsError.value = '混音加载失败，请重新生成或点击重试。'
  })
  loadCurrentMix(true)
})

onBeforeUnmount(() => {
  try {
    ws?.destroy()
  } catch {
    /* noop */
  }
  ws = null
})

watch(
  () => store.project?.latest_mix_url,
  () => {
    loadCurrentMix()
  },
)

// Starting a segment preview pauses the full mix; never play two sources at once.
watch(
  () => store.previewingSegmentId,
  (id) => {
    if (id && ws && ws.isPlaying()) ws.pause()
  },
)

// Clicking a segment card / block asks the player to jump to its start time.
watch(
  () => store.seekNonce,
  () => {
    const seg = store.selectedSegment
    if (!seg) return
    if (store.previewingSegmentId) store.stopClipPreview()
    if (!ws || !wsReady.value || !store.project?.latest_mix_url) return
    const target = clamp(seg.start_time + 0.002, 0, Math.max(0, duration.value - 0.01))
    ws.setTime(target)
    currentTime.value = target
  },
)

// ------------------------------------------------------------------ controls
async function togglePlay() {
  if (!ws || !wsReady.value || !store.project?.latest_mix_url) return
  if (ws.isPlaying()) {
    ws.pause()
    return
  }
  if (store.previewingSegmentId) store.stopClipPreview()
  // If playing resumes at/after the end, restart from the top.
  if (duration.value > 0 && currentTime.value >= duration.value - 0.03) ws.setTime(0)
  try {
    await ws.play()
  } catch {
    wsError.value = '浏览器未能开始播放，请再次点击播放。'
  }
}

function stopPlayback() {
  if (!ws) return
  try {
    if (ws.isPlaying()) ws.pause()
    ws.setTime(0)
  } catch {
    /* noop */
  }
  currentTime.value = 0
  if (!store.previewingSegmentId) store.setPlayingSegment(null)
}

function skip(delta: number) {
  if (!ws || !wsReady.value) return
  const total = duration.value || totalDuration.value
  const next = clamp(currentTime.value + delta, 0, Math.max(0, total - 0.01))
  ws.setTime(next)
  currentTime.value = next
}

function setRate(value: number) {
  rate.value = value
  if (ws && wsReady.value) ws.setPlaybackRate(value)
}

function clickBlock(segId: string) {
  store.selectSegment(segId)
}

const isBlockActive = (id: string) => store.playingSegmentId === id
const isBlockSelected = (id: string) => store.selectedSegmentId === id
</script>

<template>
  <section class="panel timeline-panel" data-testid="timeline">
    <header class="timeline-head">
      <div class="timeline-title-wrap">
        <h2 class="panel-title">
          <el-icon class="title-icon"><Headset /></el-icon>
          时间轴与播放器
        </h2>
        <span class="timeline-sub mono">{{ readySummary }} · 总时长 {{ formatTime(totalDuration) }}</span>
      </div>
      <div class="timeline-head-right">
        <span
          v-if="validity"
          class="chip"
          :class="validity.ok ? 'chip-ok' : 'chip-danger'"
          data-testid="timeline-validity"
        >
          <span class="chip-dot" />{{ validity.text }}
        </span>
        <span v-if="store.project?.latest_mix_asset_id" class="chip chip-accent">已就绪</span>
        <span v-if="!hasSegments" class="chip">等待导入对白</span>
      </div>
    </header>

    <!-- Segment blocks positioned on the absolute timeline -->
    <div class="timeline-strip-wrap">
      <div class="timeline-track" role="list" aria-label="时间轴片段">
        <button
          v-for="block in blocks"
          :key="block.id"
          class="timeline-block"
          :class="[block.tone, { 'is-active': isBlockActive(block.id), 'is-selected': isBlockSelected(block.id) }]"
          type="button"
          role="listitem"
          :style="{ left: block.geometry.left, width: block.geometry.width }"
          :title="`${block.orderIndex}. ${block.speaker_name} · ${formatTime(block.start_time)}–${formatTime(block.end_time)}`"
          :data-testid="`timeline-block-${block.orderIndex - 1}`"
          @click="clickBlock(block.id)"
        >
          <span class="block-label">{{ block.speaker_name }} · {{ block.text }}</span>
        </button>
        <div v-if="!blocks.length" class="timeline-track-empty">导入对白后，片段会按开始时间排列在这里</div>
      </div>
      <div v-if="blocks.length" class="timeline-ruler" aria-hidden="true">
        <span v-for="tick in rulerTicks" :key="tick.left" class="ruler-tick mono" :style="{ left: tick.left }">
          {{ tick.label }}
        </span>
      </div>
    </div>

    <!-- Waveform stage -->
    <div class="wave-stage" :class="{ 'has-mix': hasMix && wsReady }">
      <div ref="waveEl" class="wave-canvas" data-testid="waveform" />
      <div class="wave-grid" aria-hidden="true" />
      <div v-if="!hasMix && !wsLoading" class="wave-overlay">
        <div class="wave-overlay-icon">
          <svg viewBox="0 0 64 32" width="72" height="36" aria-hidden="true">
            <g fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round">
              <path d="M4 16h3M11 16h2M27 16h2M43 16h2M59 16h2" opacity=".45" />
              <path d="M16 11v10M20 7v18M24 12v8M31 9v14M35 5v22M39 10v12M47 8v16M51 12v8M55 14v4" />
            </g>
          </svg>
        </div>
        <p class="wave-overlay-title">{{ hasSegments ? '还没有完整混音' : '生成全部片段后，这里会出现波形' }}</p>
        <p class="wave-overlay-desc">
          {{ hasSegments ? '点击右上角「生成全部」，系统会按时间轴拼接片段并保留空白间隔。' : '先导入一段对话，为角色选择音色，再开始生成。' }}
        </p>
      </div>
      <div v-if="wsLoading" class="wave-overlay is-loading">
        <el-icon class="spin" :size="22"><Loading /></el-icon>
        <span>正在加载波形…</span>
      </div>
      <div v-if="wsError" class="wave-overlay is-error">
        <el-icon :size="20"><WarningFilled /></el-icon>
        <span>{{ wsError }}</span>
        <button class="btn-ghost btn-small" type="button" @click="reloadMix">
          <el-icon><Refresh /></el-icon>重试
        </button>
      </div>
      <div v-if="hasMix" class="wave-progress-line" :style="{ width: `${progressPercent}%` }" aria-hidden="true" />
    </div>

    <!-- Transport -->
    <div class="player-controls">
      <div class="transport">
        <button
          class="play-btn"
          type="button"
          :disabled="!hasMix || !wsReady"
          :aria-label="isPlaying ? '暂停' : '播放完整混音'"
          :title="hasMix ? (isPlaying ? '暂停' : '播放完整混音') : '先生成全部片段'"
          data-testid="player-play"
          :data-playing="isPlaying ? 'true' : 'false'"
          @click="togglePlay"
        >
          <el-icon :size="18">
            <VideoPause v-if="isPlaying" />
            <VideoPlay v-else />
          </el-icon>
        </button>
        <button class="icon-btn player-skip" type="button" title="停止并回到开头" aria-label="停止" :disabled="!hasMix || !wsReady" data-testid="player-stop" @click="stopPlayback">
          <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><rect x="3" y="3" width="10" height="10" rx="1.5" fill="currentColor" /></svg>
        </button>
        <button class="icon-btn player-skip" type="button" title="后退 5 秒" aria-label="后退 5 秒" :disabled="!hasMix || !wsReady" @click="skip(-5)">
          <el-icon><DArrowLeft /></el-icon>
        </button>
        <button class="icon-btn player-skip" type="button" title="前进 5 秒" aria-label="前进 5 秒" :disabled="!hasMix || !wsReady" @click="skip(5)">
          <el-icon><DArrowRight /></el-icon>
        </button>
      </div>

      <div class="time-readout mono" data-testid="player-time">
        <span class="time-now">{{ elapsedDisplay }}</span>
        <span class="time-sep">/</span>
        <span class="time-total">{{ totalDisplay }}</span>
      </div>

      <div class="rate-group" role="group" aria-label="试听倍速">
        <span class="rate-label">倍速</span>
        <button
          v-for="r in rates"
          :key="r"
          class="rate-btn mono"
          :class="{ 'is-active': rate === r }"
          type="button"
          :aria-pressed="rate === r"
          :data-testid="`player-rate-${r}`"
          @click="setRate(r)"
        >
          {{ r }}×
        </button>
      </div>

      <div class="player-hint">
        <template v-if="store.project?.latest_mix_asset_id">
          <span class="chip" :class="store.isJobActive ? 'chip-accent' : 'chip-ok'">
            {{ store.isJobActive ? '正在更新混音…' : '完整混音可试听' }}
          </span>
        </template>
        <span v-else-if="hasSegments && !store.isJobActive" class="hint-text">点击片段可预览波形起点；完整播放需先生成全部片段。</span>
      </div>
    </div>
  </section>
</template>

<style scoped>
.timeline-panel {
  margin-top: 18px;
  overflow: hidden;
}
.timeline-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 16px 22px 10px;
}
.timeline-title-wrap {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
}
.title-icon {
  color: var(--accent);
  font-size: 17px;
}
.timeline-sub {
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.01em;
}
.timeline-head-right {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.timeline-strip-wrap {
  padding: 8px 22px 0;
}
.timeline-track {
  position: relative;
  height: 34px;
  border-radius: 10px;
  background: rgba(5, 8, 14, 0.5);
  border: 1px solid var(--line);
  overflow: hidden;
  background-image: linear-gradient(90deg, rgba(255, 255, 255, 0.035) 1px, transparent 1px);
  background-size: 10% 100%;
}
.timeline-block {
  --tone: var(--accent);
  --tone-rgb: 245, 180, 92;
  position: absolute;
  top: 3px;
  bottom: 3px;
  min-width: 10px;
  padding: 0 7px;
  border-radius: 7px;
  border: 1px solid rgba(var(--tone-rgb), 0.4);
  background: linear-gradient(180deg, rgba(var(--tone-rgb), 0.28), rgba(var(--tone-rgb), 0.14));
  color: #f9f5ec;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1;
  text-align: left;
  cursor: pointer;
  overflow: hidden;
  white-space: nowrap;
  transition: background 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease, filter 0.2s ease;
}
.timeline-block:hover {
  border-color: rgba(var(--tone-rgb), 0.75);
  filter: brightness(1.12);
  z-index: 2;
}
.timeline-block.is-selected {
  border-color: rgba(var(--tone-rgb), 0.9);
  box-shadow: 0 0 0 1px rgba(var(--tone-rgb), 0.35);
  z-index: 2;
}
.timeline-block.is-active {
  background: linear-gradient(180deg, rgba(var(--tone-rgb), 0.62), rgba(var(--tone-rgb), 0.34));
  border-color: var(--tone);
  box-shadow: 0 0 18px rgba(var(--tone-rgb), 0.38), inset 0 0 0 1px rgba(255, 255, 255, 0.22);
  color: #fff;
  z-index: 3;
}
.block-label {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.timeline-track-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11.5px;
  color: var(--muted);
}
.timeline-ruler {
  position: relative;
  height: 20px;
  margin-top: 4px;
}
.ruler-tick {
  position: absolute;
  top: 0;
  transform: translateX(-50%);
  font-size: 9.5px;
  color: var(--muted);
  white-space: nowrap;
}
.ruler-tick:first-child {
  transform: translateX(0);
}
.ruler-tick:last-child {
  transform: translateX(-100%);
}

.wave-stage {
  position: relative;
  margin: 8px 22px 0;
  height: 112px;
  border-radius: 14px;
  background: linear-gradient(180deg, rgba(6, 9, 15, 0.62), rgba(8, 12, 19, 0.45));
  border: 1px solid var(--line);
  overflow: hidden;
}
.wave-canvas {
  position: absolute;
  inset: 0;
  padding: 15px 14px;
  opacity: 0;
  transition: opacity 0.25s ease;
}
.wave-stage.has-mix .wave-canvas {
  opacity: 1;
}
.wave-grid {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image: linear-gradient(90deg, rgba(255, 255, 255, 0.035) 1px, transparent 1px);
  background-size: 8.3333% 100%;
  mask-image: linear-gradient(180deg, transparent, #000 20%, #000 80%, transparent);
}
.wave-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 10px 20px;
  text-align: center;
  background: rgba(8, 11, 18, 0.55);
  z-index: 3;
}
.wave-overlay.is-loading {
  flex-direction: row;
  gap: 9px;
  color: var(--text-2);
  font-size: 12.5px;
}
.wave-overlay.is-error {
  flex-direction: row;
  flex-wrap: wrap;
  gap: 8px;
  color: #ffb1b1;
  font-size: 12.5px;
}
.wave-overlay-icon {
  color: rgba(245, 180, 92, 0.55);
  margin-bottom: 2px;
}
.wave-overlay-title {
  margin: 0;
  font-size: 13px;
  font-weight: 650;
  color: var(--text-2);
}
.wave-overlay-desc {
  margin: 0;
  font-size: 11.5px;
  color: var(--muted);
  max-width: 480px;
}
.wave-progress-line {
  position: absolute;
  top: 0;
  left: 0;
  height: 2px;
  background: linear-gradient(90deg, rgba(245, 180, 92, 0.15), var(--accent));
  transition: width 0.12s linear;
  z-index: 2;
  pointer-events: none;
}

.player-controls {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 22px 16px;
}
.transport {
  display: flex;
  align-items: center;
  gap: 4px;
}
.play-btn {
  width: 42px;
  height: 42px;
  border-radius: 50%;
  border: none;
  background: linear-gradient(145deg, var(--accent-strong), var(--accent));
  color: var(--accent-ink);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  box-shadow: 0 8px 22px rgba(245, 180, 92, 0.25), inset 0 1px 0 rgba(255, 255, 255, 0.35);
  transition: transform 0.15s ease, box-shadow 0.2s ease, opacity 0.2s ease;
  margin-right: 4px;
}
.play-btn:hover:not(:disabled) {
  transform: translateY(-1px) scale(1.03);
  box-shadow: 0 10px 26px rgba(245, 180, 92, 0.34), inset 0 1px 0 rgba(255, 255, 255, 0.35);
}
.play-btn:active:not(:disabled) {
  transform: scale(0.97);
}
.play-btn:disabled {
  opacity: 0.38;
  cursor: not-allowed;
  box-shadow: none;
}
.player-skip {
  width: 32px;
  height: 32px;
}
.time-readout {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  padding: 5px 11px;
  border-radius: 10px;
  background: rgba(5, 8, 14, 0.5);
  border: 1px solid var(--line);
  font-size: 12.5px;
  line-height: 1.3;
}
.time-now {
  color: var(--accent-strong);
  font-weight: 600;
}
.time-sep,
.time-total {
  color: var(--muted);
}
.rate-group {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border-radius: 10px;
  background: rgba(5, 8, 14, 0.5);
  border: 1px solid var(--line);
}
.rate-label {
  padding: 0 6px 0 7px;
  font-size: 11px;
  color: var(--muted);
}
.rate-btn {
  border: none;
  background: transparent;
  color: var(--muted);
  font-size: 11px;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 7px;
  cursor: pointer;
  transition: background 0.2s ease, color 0.2s ease;
}
.rate-btn:hover {
  color: var(--text);
  background: rgba(255, 255, 255, 0.06);
}
.rate-btn.is-active {
  background: rgba(245, 180, 92, 0.16);
  color: var(--accent-strong);
}
.player-hint {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.hint-text {
  font-size: 11.5px;
  color: var(--muted);
}

@media (max-width: 760px) {
  .timeline-head,
  .timeline-strip-wrap {
    padding-left: 14px;
    padding-right: 14px;
  }
  .wave-stage {
    margin-left: 14px;
    margin-right: 14px;
    height: 104px;
  }
  .player-controls {
    padding: 10px 14px 14px;
    gap: 8px;
  }
  .player-hint {
    margin-left: 0;
    width: 100%;
  }
  .timeline-sub {
    display: none;
  }
}
</style>
