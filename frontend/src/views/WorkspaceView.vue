<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  ArrowDown,
  ArrowLeft,
  CircleCheckFilled,
  Clock,
  Close,
  DataAnalysis,
  DocumentAdd,
  Download,
  Headset,
  InfoFilled,
  Loading,
  MagicStick,
  Microphone,
  Plus,
  RefreshRight,
  Setting,
  Timer,
  UserFilled,
  VideoPlay,
  WarningFilled,
} from '@element-plus/icons-vue'
import { errorMessage } from '@/api/client'
import { useAppStore } from '@/stores/app'
import { useProjectStore } from '@/stores/project'
import { EMOTION_OPTIONS } from '@/constants'
import type { ExportFormat, Voice } from '@/types'
import { formatBytes, formatTime } from '@/utils/time'
import { toneClass } from '@/utils/colors'
import { useVoicePreview } from '@/composables/useVoicePreview'
import SegmentCard from '@/components/SegmentCard.vue'
import VoiceCard from '@/components/VoiceCard.vue'
import TimelinePlayer from '@/components/TimelinePlayer.vue'
import JobBanner from '@/components/JobBanner.vue'
import ImportDialog from '@/components/ImportDialog.vue'
import AutoLayoutDialog from '@/components/AutoLayoutDialog.vue'
import RoleBindDialog from '@/components/RoleBindDialog.vue'
import VoiceCloneDialog from '@/components/VoiceCloneDialog.vue'

const route = useRoute()
const router = useRouter()
const store = useProjectStore()
const appStore = useAppStore()
const { stop: stopVoicePreview } = useVoicePreview()

const projectId = computed(() => String(route.params.id ?? ''))

const importVisible = ref(false)
const autoLayoutVisible = ref(false)
const roleBindVisible = ref(false)
const cloneVisible = ref(false)
const generating = ref(false)
const exportError = ref<string | null>(null)

const ordered = computed(() => store.orderedSegments)
const pendingCount = computed(() => store.pendingSegments.length)
const readyCount = computed(() => store.segments.filter((s) => s.status === 'ready').length)
const selectedIndex = computed(() => {
  const id = store.selectedSegmentId
  if (!id) return -1
  return ordered.value.findIndex((s) => s.id === id)
})
const selectedVoiceId = computed(() => store.selectedSegment?.voice_id ?? null)
const selectedVoiceMissingRef = computed(
  () => !!store.selectedVoice && store.selectedVoice.type === 'cloned' && !store.selectedVoice.reference_text?.trim(),
)
const selectedAdvisory = computed(() => {
  const id = store.selectedSegment?.id
  return id ? store.advisories[id] ?? null : null
})
const primaryGenerateLabel = computed(() => {
  if (store.isJobActive) return '生成中…'
  if (!store.segments.length) return '生成全部片段'
  if (pendingCount.value > 0) return `生成待处理片段（${pendingCount.value}）`
  return '重新生成全部'
})
const canExport = computed(() => !store.isBusy && store.segments.length > 0 && readyCount.value > 0)
const selectedTargetDuration = computed(() => {
  const seg = store.selectedSegment
  return seg ? Math.max(0, seg.end_time - seg.start_time) : 0
})

const params = reactive({
  speed: 1,
  volume: 1,
  emotion: 'neutral',
  allow_overrun: false,
})

function syncParams() {
  const seg = store.selectedSegment
  params.speed = seg?.speed ?? 1
  params.volume = seg?.volume ?? 1
  params.emotion = seg?.emotion ?? 'neutral'
  params.allow_overrun = seg?.allow_overrun ?? false
}

watch(
  () => store.selectedSegment?.id,
  () => syncParams(),
  { immediate: true },
)

watch(
  () => projectId.value,
  (id) => {
    if (id) void store.loadProject(id)
  },
)

async function reload() {
  if (projectId.value) await store.loadProject(projectId.value)
}

// ------------------------------------------------------------------ toolbar
function openImport() {
  importVisible.value = true
}

async function onAddSegment() {
  if (store.isBusy) return
  try {
    await store.addSegment()
  } catch (err) {
    ElMessage.error(errorMessage(err, '新增片段失败'))
  }
}

function onImported() {
  exportError.value = null
}

function onAutoLayoutApplied(warnings: string[]) {
  if (warnings.length) ElMessage.warning(warnings[0])
}

async function onGeneratePrimary() {
  if (store.isJobActive || generating.value) return
  if (!store.segments.length) {
    ElMessage.info('请先导入对话文本或新增片段。')
    return
  }
  generating.value = true
  try {
    const force = pendingCount.value === 0
    await store.generateAll(force)
  } catch (err) {
    ElMessage.error(errorMessage(err, '创建生成任务失败'))
  } finally {
    generating.value = false
  }
}

async function onGenerateAllForce() {
  if (store.isJobActive || generating.value) return
  if (!store.segments.length) return
  generating.value = true
  try {
    await store.generateAll(true)
  } catch (err) {
    ElMessage.error(errorMessage(err, '创建生成任务失败'))
  } finally {
    generating.value = false
  }
}

// ------------------------------------------------------------------ params
async function saveParams(patch: Partial<{ speed: number; volume: number; emotion: string | null; allow_overrun: boolean }>) {
  const seg = store.selectedSegment
  if (!seg) return
  try {
    await store.updateSegment(seg.id, patch)
  } catch (err) {
    ElMessage.error(errorMessage(err, '保存片段参数失败'))
    syncParams()
  }
}

function onSpeedChange(value: number | number[]) {
  const next = Array.isArray(value) ? value[0] : value
  params.speed = next
  void saveParams({ speed: next })
}

function onVolumeChange(value: number | number[]) {
  const next = Array.isArray(value) ? value[0] : value
  params.volume = next
  void saveParams({ volume: next })
}

function onEmotionChange(value: string) {
  params.emotion = value
  void saveParams({ emotion: value })
}

function onAllowOverrunChange(value: string | number | boolean) {
  params.allow_overrun = Boolean(value)
  void saveParams({ allow_overrun: params.allow_overrun })
}

async function applySuggestedDuration() {
  const seg = store.selectedSegment
  const suggested = selectedAdvisory.value?.suggested_min_duration
  if (!seg || !suggested) return
  const nextEnd = Math.round((seg.start_time + suggested) * 1000) / 1000
  try {
    await store.updateSegment(seg.id, { end_time: nextEnd })
    ElMessage.success(`已把结束时间调整为 ${formatTime(nextEnd)}`)
  } catch (err) {
    ElMessage.error(errorMessage(err, '调整结束时间失败，可能与下一段重叠'))
    void store.refreshValidation()
  }
}

async function assignVoice(voice: Voice) {
  const seg = store.selectedSegment
  if (!seg || store.isBusy) return
  if (seg.voice_id === voice.id) return
  try {
    await store.updateSegment(seg.id, { voice_id: voice.id })
  } catch (err) {
    ElMessage.error(errorMessage(err, '切换音色失败'))
  }
}

function focusIssue(segmentId: string | null | undefined) {
  if (!segmentId) return
  store.selectSegment(segmentId)
}

function dismissWarnings() {
  store.lastWarnings = []
}

// ------------------------------------------------------------------ export
async function runExport(format: ExportFormat) {
  if (store.exporting) return
  exportError.value = null
  if (!store.segments.length) {
    ElMessage.info('项目还没有片段，无法导出。')
    return
  }
  try {
    const res = await store.exportProject(format)
    const label = format === 'all' ? '全部格式' : format.toUpperCase()
    ElMessage.success(`已导出 ${label}，共 ${res.files.length} 个文件`)
  } catch (err) {
    const msg = errorMessage(err, '导出失败')
    exportError.value = msg
    ElMessage.error(msg)
  }
}

function onClonedVoice() {
  void store.refreshVoices()
}

function backToProjects() {
  store.cleanup()
  stopVoicePreview()
  void router.push({ name: 'projects' })
}

void store.loadProject(projectId.value)

onBeforeUnmount(() => {
  store.cleanup()
  stopVoicePreview()
})
</script>

<template>
  <div class="workspace-view" data-testid="workspace-view">
    <!-- loading -->
    <div v-if="store.loading && !store.project" class="panel ws-state" aria-busy="true" data-testid="workspace-loading">
      <el-icon class="spin ws-state-icon"><Loading /></el-icon>
      <h3>正在加载项目…</h3>
      <p>读取对话片段、音色列表与时间轴校验结果</p>
    </div>

    <!-- load error -->
    <div v-else-if="store.loadError && !store.project" class="panel ws-state is-error" role="alert" data-testid="workspace-error">
      <el-icon class="ws-state-icon"><WarningFilled /></el-icon>
      <h3>无法打开该项目</h3>
      <p>{{ store.loadError }}</p>
      <div class="ws-state-actions">
        <button class="btn-ghost is-accent" type="button" @click="reload">
          <el-icon><RefreshRight /></el-icon>
          重试
        </button>
        <button class="btn-ghost" type="button" @click="backToProjects">
          <el-icon><ArrowLeft /></el-icon>
          返回项目列表
        </button>
      </div>
    </div>

    <template v-else-if="store.project">
      <!-- header -->
      <section class="panel ws-header">
        <div class="ws-header-top">
          <div class="ws-title-block">
            <button class="link-btn ws-back" type="button" @click="backToProjects">
              <el-icon><ArrowLeft /></el-icon>
              项目列表
            </button>
            <h1 class="ws-title" data-testid="workspace-title">{{ store.project.name }}</h1>
            <p v-if="store.project.description" class="ws-desc">{{ store.project.description }}</p>
            <div class="ws-meta">
              <span class="chip">
                <el-icon><DocumentAdd /></el-icon>
                {{ store.segments.length }} 段台词
              </span>
              <span class="chip">
                <el-icon><Clock /></el-icon>
                总时长 <b class="mono">{{ formatTime(store.project.total_duration) }}</b>
              </span>
              <span class="chip" :class="{ 'chip-ok': readyCount > 0 && readyCount === store.segments.length }">
                <el-icon><CircleCheckFilled /></el-icon>
                已生成 {{ readyCount }} / {{ store.segments.length }}
              </span>
              <span v-if="appStore.isMock" class="chip chip-warn" data-testid="ws-mock-notice">
                Mock 测试音 · 非真实语音克隆
              </span>
            </div>
          </div>
          <div class="ws-header-actions">
            <button class="btn-ghost" type="button" :disabled="store.isBusy" data-testid="ws-import-btn" @click="openImport">
              <el-icon><DocumentAdd /></el-icon>
              导入对话
            </button>
            <button class="btn-ghost" type="button" :disabled="store.isBusy" data-testid="ws-add-segment-btn" @click="onAddSegment">
              <el-icon><Plus /></el-icon>
              新增片段
            </button>
            <button
              class="btn-ghost"
              type="button"
              :disabled="store.isBusy || !store.segments.length"
              data-testid="ws-autolayout-btn"
              @click="autoLayoutVisible = true"
            >
              <el-icon><MagicStick /></el-icon>
              自动排布
            </button>
            <button
              class="btn-ghost"
              type="button"
              :disabled="store.isBusy || !store.speakerRoles.length"
              data-testid="ws-role-bind-btn"
              @click="roleBindVisible = true"
            >
              <el-icon><UserFilled /></el-icon>
              角色绑定音色
            </button>
            <button class="btn-ghost" type="button" data-testid="ws-clone-btn" @click="cloneVisible = true">
              <el-icon><Microphone /></el-icon>
              克隆音色
            </button>
          </div>
        </div>

        <div class="ws-generate-bar">
          <el-button
            type="primary"
            size="large"
            :icon="VideoPlay"
            :loading="generating || store.isJobActive"
            :disabled="store.isJobActive || !store.segments.length"
            data-testid="ws-generate-btn"
            @click="onGeneratePrimary"
          >
            {{ primaryGenerateLabel }}
          </el-button>
          <button
            v-if="pendingCount > 0 && store.segments.length > 0"
            class="btn-ghost"
            type="button"
            :disabled="store.isJobActive || generating"
            data-testid="ws-regenerate-btn"
            @click="onGenerateAllForce"
          >
            <el-icon><RefreshRight /></el-icon>
            全部重新生成
          </button>
          <span class="ws-generate-hint">
            <el-icon><InfoFilled /></el-icon>
            已生成的片段在文本、音色或时间未变时会复用缓存；单个片段失败不会影响其他片段。
          </span>
        </div>
      </section>

      <JobBanner />

      <!-- warnings & validation -->
      <div v-if="store.lastWarnings.length" class="ws-warning" role="status" data-testid="ws-warnings">
        <el-icon><WarningFilled /></el-icon>
        <div class="ws-warning-body">
          <p v-for="(w, i) in store.lastWarnings" :key="i">{{ w }}</p>
        </div>
        <button class="icon-btn" type="button" aria-label="关闭提示" @click="dismissWarnings">
          <el-icon><Close /></el-icon>
        </button>
      </div>

      <div v-if="store.validationIssues.length" class="ws-issues" role="alert" data-testid="ws-validation-issues">
        <div class="ws-issues-head">
          <el-icon><WarningFilled /></el-icon>
          <strong>时间轴存在 {{ store.validationIssues.length }} 个问题，请先修正再生成或导出</strong>
        </div>
        <ul class="ws-issues-list">
          <li v-for="(issue, i) in store.validationIssues" :key="`${issue.code}-${i}`">
            <button v-if="issue.segment_id" class="link-btn" type="button" @click="focusIssue(issue.segment_id)">
              {{ issue.message }}
            </button>
            <span v-else>{{ issue.message }}</span>
          </li>
        </ul>
      </div>

      <!-- main: left dialogue, right settings -->
      <div class="ws-main">
        <section class="panel ws-dialogue">
          <header class="panel-header is-divided">
            <h2 class="panel-title">
              <el-icon><Headset /></el-icon>
              对话片段
              <small>{{ ordered.length }} SEGMENTS</small>
            </h2>
            <div class="ws-dialogue-tools">
              <span class="section-hint">点击片段后可编辑台词、时间与音色参数</span>
            </div>
          </header>
          <div class="ws-dialogue-body">
            <div v-if="!ordered.length" class="empty-state" data-testid="ws-empty-segments">
              <span class="empty-icon"><el-icon><DocumentAdd /></el-icon></span>
              <h3 class="empty-title">还没有对话片段</h3>
              <p class="empty-desc">
                导入一段按行书写的对话文本（例如「小明：你好」），系统会自动识别角色并拆分为片段；也可以先手动新增一段。
              </p>
              <div class="ws-empty-actions">
                <el-button type="primary" :icon="DocumentAdd" data-testid="ws-empty-import" @click="openImport">导入对话</el-button>
                <el-button :icon="Plus" data-testid="ws-empty-add" @click="onAddSegment">新增片段</el-button>
              </div>
            </div>
            <TransitionGroup v-else name="seg-list" tag="div" class="seg-list" data-testid="segment-list">
              <SegmentCard
                v-for="(segment, index) in ordered"
                :key="segment.id"
                :segment="segment"
                :index="index + 1"
                :total="ordered.length"
                :selected="segment.id === store.selectedSegmentId"
                :playing="segment.id === store.playingSegmentId"
                :previewing="segment.id === store.previewingSegmentId"
                :voice="segment.voice_id ? store.voicesById[segment.voice_id] ?? null : null"
                :advisory="store.advisories[segment.id] ?? null"
                :busy="store.isBusy"
              />
            </TransitionGroup>
          </div>
        </section>

        <aside class="ws-side">
          <!-- selected segment parameters -->
          <section class="panel ws-params">
            <header class="panel-header is-divided">
              <h2 class="panel-title">
                <el-icon><Setting /></el-icon>
                音色与参数
                <small v-if="selectedIndex >= 0">#{{ selectedIndex + 1 }}</small>
              </h2>
            </header>
            <div class="panel-body">
              <template v-if="store.selectedSegment">
                <div class="ws-current-seg">
                  <span class="ws-speaker" :class="toneClass(store.selectedSegment.speaker_name || '旁白')">
                    {{ store.selectedSegment.speaker_name || '旁白' }}
                  </span>
                  <span class="ws-target mono">
                    目标 {{ formatTime(selectedTargetDuration) }}
                    <span class="muted"> · {{ formatTime(store.selectedSegment.start_time) }} → {{ formatTime(store.selectedSegment.end_time) }}</span>
                  </span>
                </div>
                <p class="ws-current-text">{{ store.selectedSegment.text }}</p>

                <div class="ws-field">
                  <label class="ws-label">选择音色</label>
                  <div class="ws-voice-list" data-testid="ws-voice-list">
                    <VoiceCard
                      v-for="voice in store.voices"
                      :key="voice.id"
                      :voice="voice"
                      compact
                      selectable
                      :selected="voice.id === selectedVoiceId"
                      @select="assignVoice"
                    />
                  </div>
                  <div v-if="!selectedVoiceId" class="ws-inline-warn" data-testid="ws-no-voice">
                    <el-icon><WarningFilled /></el-icon>
                    该片段尚未绑定音色，请先选择一个音色。
                  </div>
                  <div v-if="selectedVoiceMissingRef" class="ws-inline-warn" data-testid="ws-missing-ref">
                    <el-icon><WarningFilled /></el-icon>
                    这个克隆音色缺少参考文本，真实模型生成会失败，请到音色库补全。
                  </div>
                  <button class="link-btn ws-clone-link" type="button" data-testid="ws-clone-link" @click="cloneVisible = true">
                    <el-icon><Microphone /></el-icon>
                    克隆新的自定义音色
                  </button>
                </div>

                <div class="ws-field">
                  <div class="ws-label-row">
                    <label class="ws-label">语速</label>
                    <span class="ws-value mono" data-testid="ws-speed-value">{{ params.speed.toFixed(2) }}×</span>
                  </div>
                  <el-slider
                    v-model="params.speed"
                    :min="0.75"
                    :max="1.35"
                    :step="0.01"
                    :marks="{ 0.75: '0.75', 1: '1.0', 1.35: '1.35' }"
                    :disabled="store.isBusy"
                    data-testid="ws-speed-slider"
                    @change="onSpeedChange"
                  />
                  <p class="ws-hint">模型语速与 FFmpeg atempo 会在 0.75～1.35 倍内调整，超出范围不会生效。</p>
                </div>

                <div class="ws-field">
                  <div class="ws-label-row">
                    <label class="ws-label">音量</label>
                    <span class="ws-value mono" data-testid="ws-volume-value">{{ params.volume.toFixed(2) }}</span>
                  </div>
                  <el-slider
                    v-model="params.volume"
                    :min="0.1"
                    :max="2"
                    :step="0.05"
                    :disabled="store.isBusy"
                    data-testid="ws-volume-slider"
                    @change="onVolumeChange"
                  />
                </div>

                <div class="ws-field ws-field-inline">
                  <label class="ws-label">情绪</label>
                  <el-select
                    v-model="params.emotion"
                    size="default"
                    :disabled="store.isBusy"
                    data-testid="ws-emotion-select"
                    @change="onEmotionChange"
                  >
                    <el-option v-for="opt in EMOTION_OPTIONS" :key="opt.value" :label="opt.label" :value="opt.value" />
                  </el-select>
                </div>

                <div class="ws-field ws-field-inline">
                  <div class="ws-switch-copy">
                    <label class="ws-label">允许轻微超时</label>
                    <p class="ws-hint">自动加速到上限仍超出目标时长时，接受少量超时而不是报错；关闭则要求你延长时间。</p>
                  </div>
                  <el-switch
                    v-model="params.allow_overrun"
                    :disabled="store.isBusy"
                    data-testid="ws-overrun-switch"
                    @change="onAllowOverrunChange"
                  />
                </div>

                <div
                  v-if="selectedAdvisory"
                  class="ws-advisory"
                  :class="{ 'is-bad': !selectedAdvisory.feasible }"
                  data-testid="ws-fit-advisory"
                >
                  <div class="ws-advisory-head">
                    <el-icon><Timer /></el-icon>
                    <span v-if="selectedAdvisory.feasible">时长安排可行</span>
                    <span v-else>当前时间不足</span>
                  </div>
                  <p>
                    {{
                      selectedAdvisory.message ||
                      `按文字估算自然时长 ${selectedAdvisory.natural_duration.toFixed(2)}s，目标 ${selectedAdvisory.target_duration.toFixed(2)}s，预计需要语速 ${selectedAdvisory.expected_rate.toFixed(2)}×。`
                    }}
                  </p>
                  <div v-if="selectedAdvisory.feasible" class="ws-advisory-meta mono">
                    自然 {{ selectedAdvisory.natural_duration.toFixed(2) }}s · 目标 {{ selectedAdvisory.target_duration.toFixed(2) }}s · 预计语速
                    {{ selectedAdvisory.expected_rate.toFixed(2) }}×
                  </div>
                  <button
                    v-if="!selectedAdvisory.feasible && selectedAdvisory.suggested_min_duration"
                    class="btn-ghost btn-small is-accent ws-apply-suggest"
                    type="button"
                    data-testid="ws-apply-suggested"
                    @click="applySuggestedDuration"
                  >
                    接受建议时长 {{ selectedAdvisory.suggested_min_duration.toFixed(2) }}s
                  </button>
                </div>
                <p v-else class="ws-hint ws-fit-hint">
                  <el-icon><DataAnalysis /></el-icon>
                  时长不足会用自然停顿与静音补齐，不会无限拉伸；长于目标不会截断，而是通过语速调整、提示延长时间或接受轻微超时处理。
                </p>
              </template>
              <div v-else class="ws-noselect">
                <el-icon><Setting /></el-icon>
                <p>在左侧选择一个对话片段后，可在这里绑定音色并调整语速、音量与情绪。</p>
              </div>
            </div>
          </section>

          <!-- export -->
          <section class="panel ws-export" data-testid="ws-export-panel">
            <header class="panel-header is-divided">
              <h2 class="panel-title">
                <el-icon><Download /></el-icon>
                导出成片
              </h2>
            </header>
            <div class="panel-body">
              <p class="section-hint ws-export-hint">
                导出前会做两遍响度标准化（约 -16 LUFS），在音频元数据写入「AI 生成语音」，并生成与时间轴一致的 SRT 字幕。
              </p>
              <div class="ws-export-actions">
                <button
                  class="btn-ghost is-accent"
                  type="button"
                  :disabled="!canExport || store.exporting"
                  data-testid="export-mp3"
                  @click="runExport('mp3')"
                >
                  <el-icon v-if="store.exporting && store.exportingFormat === 'mp3'" class="spin"><Loading /></el-icon>
                  <el-icon v-else><Download /></el-icon>
                  MP3
                </button>
                <button
                  class="btn-ghost"
                  type="button"
                  :disabled="!canExport || store.exporting"
                  data-testid="export-wav"
                  @click="runExport('wav')"
                >
                  <el-icon v-if="store.exporting && store.exportingFormat === 'wav'" class="spin"><Loading /></el-icon>
                  <el-icon v-else><Download /></el-icon>
                  WAV
                </button>
                <button
                  class="btn-ghost"
                  type="button"
                  :disabled="!canExport || store.exporting"
                  data-testid="export-srt"
                  @click="runExport('srt')"
                >
                  <el-icon v-if="store.exporting && store.exportingFormat === 'srt'" class="spin"><Loading /></el-icon>
                  <el-icon v-else><Download /></el-icon>
                  SRT 字幕
                </button>
                <button
                  class="btn-ghost"
                  type="button"
                  :disabled="!canExport || store.exporting"
                  data-testid="export-all"
                  @click="runExport('all')"
                >
                  <el-icon v-if="store.exporting && store.exportingFormat === 'all'" class="spin"><Loading /></el-icon>
                  <el-icon v-else><Download /></el-icon>
                  全部导出
                </button>
              </div>
              <p v-if="!canExport" class="ws-hint ws-export-disabled">
                {{ store.isBusy ? '任务进行中，完成后可导出。' : '至少需要一个已生成的片段才能导出音频；SRT 也需要先完成时间轴校验。' }}
              </p>
              <p v-if="exportError" class="ws-form-error" role="alert" data-testid="ws-export-error">{{ exportError }}</p>

              <div v-if="store.lastExport" class="ws-export-files" data-testid="ws-export-files">
                <div class="ws-export-files-head">
                  <span class="ws-label">最近导出</span>
                  <span class="muted">{{ store.lastExport.project_name }}</span>
                </div>
                <ul class="ws-file-list">
                  <li v-for="file in store.lastExport.files" :key="file.id" class="ws-file" :data-testid="`export-file-${file.format}`">
                    <div class="ws-file-info">
                      <span class="ws-file-format" :class="`is-${file.format}`">{{ file.format.toUpperCase() }}</span>
                      <div class="ws-file-meta">
                        <span class="ws-file-name">{{ file.filename }}</span>
                        <span class="ws-file-sub mono">
                          {{ formatBytes(file.file_size) }}
                          <template v-if="file.format !== 'srt'"> · {{ formatTime(file.duration) }}</template>
                        </span>
                      </div>
                    </div>
                    <div class="ws-file-actions">
                      <a
                        v-if="file.inline_url && file.format !== 'srt'"
                        class="icon-btn"
                        :href="file.inline_url"
                        target="_blank"
                        rel="noopener"
                        title="在浏览器中试听"
                        aria-label="试听导出音频"
                      >
                        <el-icon><VideoPlay /></el-icon>
                      </a>
                      <a
                        v-if="file.download_url"
                        class="btn-ghost btn-small"
                        :href="file.download_url"
                        :download="file.filename"
                        :data-testid="`export-download-${file.format}`"
                      >
                        <el-icon><ArrowDown /></el-icon>
                        下载
                      </a>
                    </div>
                  </li>
                </ul>
              </div>
            </div>
          </section>

          <div class="privacy-note ws-legal" data-testid="ws-legal-notice">
            <el-icon><InfoFilled /></el-icon>
            <div>
              生成音频带有「AI 生成语音」元数据标识。请仅在已获得声音授权的范围内使用，遵守发布平台规则与法律法规，不得冒充他人、伪造身份或用于误导公众。导出文件保存在本地，不会自动上传任何云端。
            </div>
          </div>
        </aside>
      </div>

      <TimelinePlayer />

      <footer class="ws-foot">
        <span class="muted">项目 ID：<span class="mono">{{ store.project.id }}</span></span>
        <span class="muted">共 {{ store.segments.length }} 段 · 已生成 {{ readyCount }} 段 · 总时长 {{ formatTime(store.project.total_duration) }}</span>
      </footer>

      <ImportDialog v-model="importVisible" :segment-count="store.segments.length" @imported="onImported" />
      <AutoLayoutDialog
        v-model="autoLayoutVisible"
        :count="store.segments.length"
        :current-total="store.project.total_duration"
        @applied="onAutoLayoutApplied"
      />
      <RoleBindDialog v-model="roleBindVisible" :roles="store.speakerRoles" />
      <VoiceCloneDialog v-model="cloneVisible" @created="onClonedVoice" />
    </template>
  </div>
</template>

<style scoped>
.workspace-view {
  display: flex;
  flex-direction: column;
  gap: 16px;
  animation: rise-in 0.3s ease both;
}

.ws-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 64px 24px;
  text-align: center;
}
.ws-state-icon {
  font-size: 32px;
  color: var(--accent);
}
.ws-state.is-error .ws-state-icon {
  color: var(--danger);
}
.ws-state h3 {
  margin: 4px 0 0;
  font-size: 16px;
  color: var(--text);
}
.ws-state p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  max-width: 440px;
}
.ws-state-actions {
  display: flex;
  gap: 10px;
  margin-top: 10px;
}

/* header */
.ws-header {
  padding: 20px 22px 18px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.ws-header-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
}
.ws-title-block {
  min-width: 0;
  flex: 1 1 340px;
}
.ws-back {
  margin-bottom: 6px;
  color: var(--muted);
}
.ws-back:hover {
  color: var(--accent);
}
.ws-title {
  margin: 0;
  font-family: var(--font-display);
  font-size: clamp(21px, 2.4vw, 28px);
  font-weight: 700;
  letter-spacing: 0.015em;
  line-height: 1.3;
  color: var(--text);
  word-break: break-word;
}
.ws-desc {
  margin: 5px 0 0;
  font-size: 13px;
  color: var(--muted);
  line-height: 1.6;
}
.ws-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}
.ws-meta .chip .el-icon {
  font-size: 11px;
}
.ws-header-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: flex-end;
}
.ws-generate-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}
.ws-generate-hint {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.5;
}
.ws-generate-hint .el-icon {
  flex-shrink: 0;
  color: var(--accent);
}

/* warning & issues */
.ws-warning {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 12px;
  border-radius: 14px;
  border: 1px solid rgba(245, 180, 92, 0.24);
  background: rgba(245, 180, 92, 0.08);
  color: #ecd3ad;
  font-size: 12.5px;
  line-height: 1.6;
}
.ws-warning > .el-icon {
  flex-shrink: 0;
  margin-top: 3px;
  color: var(--accent);
}
.ws-warning-body {
  flex: 1;
  min-width: 0;
}
.ws-warning-body p {
  margin: 0;
}
.ws-warning-body p + p {
  margin-top: 3px;
}

.ws-issues {
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid rgba(255, 120, 120, 0.28);
  background: rgba(255, 120, 120, 0.08);
  color: #ffb3b3;
  font-size: 12.5px;
  line-height: 1.6;
}
.ws-issues-head {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  color: #ffc2c2;
}
.ws-issues-list {
  margin: 6px 0 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.ws-issues-list .link-btn {
  color: #ffc2c2;
  font-weight: 500;
  text-align: left;
  white-space: normal;
}
.ws-issues-list .link-btn:hover {
  color: #fff;
}

/* main grid */
.ws-main {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(340px, 400px);
  gap: 16px;
  align-items: start;
}
.ws-dialogue {
  min-width: 0;
  overflow: hidden;
}
.ws-dialogue-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ws-dialogue-body {
  padding: 4px 16px 18px;
}
.ws-empty-actions {
  display: flex;
  gap: 10px;
  margin-top: 12px;
  flex-wrap: wrap;
  justify-content: center;
}
.seg-list {
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.seg-list-enter-active,
.seg-list-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}
.seg-list-enter-from,
.seg-list-leave-to {
  opacity: 0;
  transform: translateY(6px);
}

/* sidebar */
.ws-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
  position: sticky;
  top: calc(var(--topbar-h) + 14px);
}
.ws-params .panel-body,
.ws-export .panel-body {
  padding-top: 14px;
}
.ws-current-seg {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.ws-speaker {
  display: inline-flex;
  align-items: center;
  max-width: 150px;
  padding: 2px 10px;
  border-radius: 999px;
  border: 1px solid rgba(var(--tone-rgb, 245, 180, 92), 0.34);
  background: rgba(var(--tone-rgb, 245, 180, 92), 0.12);
  color: var(--tone, var(--accent));
  font-size: 12px;
  font-weight: 650;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ws-target {
  font-size: 11.5px;
  color: var(--text-2);
}
.ws-current-text {
  margin: 9px 0 14px;
  padding: 9px 11px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: rgba(7, 10, 17, 0.35);
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--text-2);
  max-height: 96px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
}
.ws-field {
  margin-bottom: 15px;
}
.ws-field-inline {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.ws-field-inline > .el-select {
  width: 132px;
  flex-shrink: 0;
}
.ws-switch-copy {
  min-width: 0;
}
.ws-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 2px;
}
.ws-label {
  display: block;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-2);
  letter-spacing: 0.02em;
}
.ws-value {
  font-size: 12px;
  font-weight: 600;
  color: var(--accent-strong);
}
.ws-hint {
  margin: 2px 0 0;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--muted);
}
.ws-voice-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
  max-height: 248px;
  overflow-y: auto;
  padding: 2px 2px 2px 0;
  margin-bottom: 8px;
}
.ws-inline-warn {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-bottom: 8px;
  padding: 7px 9px;
  border-radius: 9px;
  border: 1px solid rgba(255, 120, 120, 0.28);
  background: rgba(255, 120, 120, 0.09);
  color: #ffb3b3;
  font-size: 12px;
  line-height: 1.5;
}
.ws-inline-warn .el-icon {
  margin-top: 2px;
  flex-shrink: 0;
}
.ws-clone-link {
  font-size: 12px;
}
.ws-advisory {
  margin-top: 4px;
  padding: 11px 12px;
  border-radius: 12px;
  border: 1px solid rgba(89, 214, 195, 0.22);
  background: rgba(89, 214, 195, 0.07);
  color: #b5e7df;
  font-size: 12px;
  line-height: 1.6;
}
.ws-advisory.is-bad {
  border-color: rgba(245, 180, 92, 0.3);
  background: rgba(245, 180, 92, 0.08);
  color: #f0d3a8;
}
.ws-advisory-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 650;
  font-size: 12.5px;
  margin-bottom: 3px;
}
.ws-advisory p {
  margin: 0;
}
.ws-advisory-meta {
  margin-top: 5px;
  font-size: 11px;
  opacity: 0.82;
}
.ws-apply-suggest {
  margin-top: 9px;
}
.ws-fit-hint {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 4px;
}
.ws-fit-hint .el-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--accent);
}
.ws-noselect {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 26px 14px;
  text-align: center;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.65;
}
.ws-noselect .el-icon {
  font-size: 24px;
  color: var(--line-strong);
}
.ws-noselect p {
  margin: 0;
  max-width: 240px;
}

/* export */
.ws-export-hint {
  margin: 0 0 11px;
}
.ws-export-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.ws-export-actions .btn-ghost {
  height: 34px;
}
.ws-export-disabled {
  margin-top: 8px;
}
.ws-form-error {
  margin: 10px 0 0;
  padding: 8px 10px;
  border-radius: 9px;
  border: 1px solid rgba(255, 120, 120, 0.3);
  background: rgba(255, 120, 120, 0.1);
  color: #ffb3b3;
  font-size: 12px;
  line-height: 1.55;
}
.ws-export-files {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}
.ws-export-files-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 11.5px;
}
.ws-file-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.ws-file {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 9px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: rgba(7, 10, 17, 0.32);
}
.ws-file-info {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}
.ws-file-format {
  flex-shrink: 0;
  width: 38px;
  height: 30px;
  border-radius: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--accent-ink);
  background: var(--accent);
}
.ws-file-format.is-wav {
  background: var(--teal);
}
.ws-file-format.is-srt {
  background: var(--violet);
  color: #1b1230;
}
.ws-file-meta {
  display: flex;
  flex-direction: column;
  min-width: 0;
  gap: 1px;
}
.ws-file-name {
  font-size: 11.5px;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 170px;
}
.ws-file-sub {
  font-size: 10.5px;
  color: var(--muted);
}
.ws-file-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}
.ws-file-actions .btn-ghost {
  text-decoration: none;
}
.ws-legal {
  margin: 0;
}

.ws-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 11.5px;
  padding: 0 4px;
}

@media (max-width: 1080px) {
  .ws-main {
    grid-template-columns: minmax(0, 1fr);
  }
  .ws-side {
    position: static;
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: start;
  }
  .ws-legal {
    grid-column: 1 / -1;
  }
}
@media (max-width: 760px) {
  .ws-side {
    display: flex;
    flex-direction: column;
  }
  .ws-header {
    padding: 16px 14px 14px;
  }
  .ws-header-actions {
    justify-content: flex-start;
  }
  .ws-header-actions .btn-ghost {
    flex: 1 1 auto;
  }
  .ws-generate-bar .el-button {
    flex: 1 1 100%;
  }
  .ws-dialogue-body {
    padding: 4px 10px 14px;
  }
  .ws-dialogue .panel-header {
    padding: 14px 14px 12px;
  }
  .ws-file-name {
    max-width: 130px;
  }
}
</style>
