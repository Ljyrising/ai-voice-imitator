import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, errorMessage } from '@/api/client'
import type {
  AutoLayoutPayload,
  ExportFormat,
  ExportResponse,
  FitAdvisory,
  ImportPayload,
  ImportResponse,
  Job,
  ProjectDetail,
  Segment,
  TimelineValidation,
  Voice,
} from '@/types'
import { ACTIVE_JOB_STATUSES, ACTIVE_SEGMENT_STATUSES, SEGMENT_STATUS_LABELS } from '@/constants'
import { enqueueSave } from '@/utils/saveQueue'

const POLL_INTERVAL = 700

export const useProjectStore = defineStore('project', () => {
  const project = ref<ProjectDetail | null>(null)
  const voices = ref<Voice[]>([])
  const loading = ref(false)
  const loadError = ref<string | null>(null)
  const selectedSegmentId = ref<string | null>(null)
  const seekNonce = ref(0)
  const playingSegmentId = ref<string | null>(null)
  const previewingSegmentId = ref<string | null>(null)
  const job = ref<Job | null>(null)
  const jobBannerVisible = ref(false)
  const validation = ref<TimelineValidation | null>(null)
  const lastWarnings = ref<string[]>([])
  const exporting = ref(false)
  const exportingFormat = ref<ExportFormat | null>(null)
  const lastExport = ref<ExportResponse | null>(null)

  let pollTimer: number | null = null
  let pollToken = 0
  let pollErrors = 0
  let pollTick = 0
  let clipAudio: HTMLAudioElement | null = null

  const segments = computed(() => project.value?.segments ?? [])
  const orderedSegments = computed(() =>
    [...segments.value].sort((a, b) => a.sort_order - b.sort_order || a.created_at.localeCompare(b.created_at)),
  )
  const timelineSegments = computed(() =>
    [...segments.value].sort((a, b) => a.start_time - b.start_time || a.sort_order - b.sort_order),
  )
  const selectedSegment = computed(() => segments.value.find((s) => s.id === selectedSegmentId.value) ?? null)
  const voicesById = computed<Record<string, Voice>>(() => Object.fromEntries(voices.value.map((v) => [v.id, v])))
  const selectedVoice = computed(() => (selectedSegment.value?.voice_id ? voicesById.value[selectedSegment.value.voice_id] ?? null : null))
  const isJobActive = computed(() => !!job.value && ACTIVE_JOB_STATUSES.includes(job.value.status))
  const isBusy = computed(() => isJobActive.value)
  const validationIssues = computed(() => validation.value?.issues ?? [])
  const advisories = computed<Record<string, FitAdvisory>>(() => {
    const map: Record<string, FitAdvisory> = {}
    for (const item of validation.value?.advisories ?? []) map[item.segment_id] = item
    return map
  })
  const currentJobSegment = computed(() =>
    job.value?.current_segment_id ? segments.value.find((s) => s.id === job.value?.current_segment_id) ?? null : null,
  )
  const pendingSegments = computed(() => segments.value.filter((s) => s.status !== 'ready'))
  const speakerRoles = computed(() => {
    const counts = new Map<string, number>()
    for (const seg of orderedSegments.value) {
      const role = seg.speaker_name || '旁白'
      counts.set(role, (counts.get(role) ?? 0) + 1)
    }
    return Array.from(counts.entries()).map(([name, count]) => ({ name, count }))
  })

  // ------------------------------------------------------------------ loading
  function _applyProject(detail: ProjectDetail) {
    project.value = detail
    if (selectedSegmentId.value && !detail.segments.some((s) => s.id === selectedSegmentId.value)) {
      selectedSegmentId.value = null
    }
    if (!selectedSegmentId.value && detail.segments.length) {
      const first = [...detail.segments].sort((a, b) => a.sort_order - b.sort_order)[0]
      selectedSegmentId.value = first?.id ?? null
    }
  }

  async function loadProject(projectId: string) {
    _stopPolling()
    stopClipPreview()
    loading.value = true
    loadError.value = null
    project.value = null
    selectedSegmentId.value = null
    playingSegmentId.value = null
    job.value = null
    jobBannerVisible.value = false
    validation.value = null
    lastWarnings.value = []
    lastExport.value = null
    try {
      const [detail, voiceList] = await Promise.all([api.getProject(projectId), api.listVoices()])
      voices.value = voiceList
      _applyProject(detail)
      if (detail.latest_job && ACTIVE_JOB_STATUSES.includes(detail.latest_job.status)) {
        startJob(detail.latest_job)
      }
      await refreshValidation()
    } catch (err) {
      loadError.value = errorMessage(err, '加载项目失败')
    } finally {
      loading.value = false
    }
  }

  async function refreshProject(silent = true): Promise<ProjectDetail | null> {
    if (!project.value) return null
    try {
      const detail = await api.getProject(project.value.id)
      _applyProject(detail)
      return detail
    } catch (err) {
      if (!silent) ElMessage.error(errorMessage(err, '刷新项目失败'))
      return null
    }
  }

  async function refreshValidation(): Promise<void> {
    if (!project.value) return
    try {
      validation.value = await api.validateProject(project.value.id)
    } catch {
      /* Validation is advisory; keep the previous result on transient errors. */
    }
  }

  async function refreshVoices(): Promise<void> {
    try {
      voices.value = await api.listVoices()
    } catch (err) {
      ElMessage.error(errorMessage(err, '刷新音色列表失败'))
    }
  }

  async function _afterMutation(selectId?: string | null) {
    if (selectId !== undefined) selectedSegmentId.value = selectId
    await refreshProject(true)
    await refreshValidation()
  }

  function selectSegment(id: string | null) {
    selectedSegmentId.value = id
    // Every explicit user selection asks the timeline player to jump to the segment start.
    seekNonce.value += 1
  }

  // ------------------------------------------------------------------ segment mutations
  async function updateSegment(
    segmentId: string,
    patch: Partial<{
      speaker_name: string
      text: string
      voice_id: string | null
      start_time: number
      end_time: number
      speed: number
      volume: number
      emotion: string | null
      allow_overrun: boolean
    }>,
  ): Promise<Segment> {
    return enqueueSave(async () => {
      const updated = await api.updateSegment(segmentId, patch)
      await _afterMutation()
      return updated
    })
  }

  async function importDialogue(payload: ImportPayload): Promise<ImportResponse> {
    const res = await api.importDialogue(project.value!.id, payload)
    lastWarnings.value = res.warnings ?? []
    await _afterMutation(res.segments?.[0]?.id ?? null)
    return res
  }

  async function addSegment(): Promise<Segment> {
    const voiceId = selectedSegment.value?.voice_id ?? voices.value[0]?.id ?? null
    const created = await api.createSegment(project.value!.id, {
      speaker_name: '旁白',
      text: '在这里输入新的台词或旁白。',
      voice_id: voiceId,
      speed: 1.0,
      volume: 1.0,
      emotion: 'neutral',
      allow_overrun: false,
    })
    lastWarnings.value = []
    await _afterMutation(created.id)
    return created
  }

  async function duplicateSegment(segmentId: string): Promise<Segment> {
    const created = await api.duplicateSegment(segmentId)
    await _afterMutation(created.id)
    return created
  }

  async function deleteSegment(segmentId: string): Promise<void> {
    const order = orderedSegments.value
    const index = order.findIndex((s) => s.id === segmentId)
    await api.deleteSegment(segmentId)
    let nextId: string | null = null
    if (order.length > 1) {
      const neighbor = order[index + 1] ?? order[index - 1]
      nextId = neighbor && neighbor.id !== segmentId ? neighbor.id : null
    }
    await _afterMutation(nextId)
  }

  async function moveSegment(segmentId: string, direction: -1 | 1): Promise<void> {
    const ids = orderedSegments.value.map((s) => s.id)
    const index = ids.indexOf(segmentId)
    const target = index + direction
    if (index < 0 || target < 0 || target >= ids.length) return
    ;[ids[index], ids[target]] = [ids[target], ids[index]]
    await api.reorderSegments(project.value!.id, ids)
    await _afterMutation()
  }

  async function bindRoleVoices(mapping: Record<string, string>): Promise<string[]> {
    const res = await api.bindRoleVoices(project.value!.id, mapping)
    await _afterMutation()
    return res.warnings ?? []
  }

  async function autoLayout(payload: AutoLayoutPayload): Promise<string[]> {
    const res = await api.autoLayout(project.value!.id, payload)
    lastWarnings.value = res.warnings ?? []
    await _afterMutation()
    return res.warnings ?? []
  }

  // ------------------------------------------------------------------ generation
  async function generateAll(force = false): Promise<Job> {
    const created = await api.generateProject(project.value!.id, force ? { force: true } : {})
    startJob(created)
    await refreshProject(true)
    return created
  }

  async function generateSegment(segmentId: string): Promise<Job> {
    const created = await api.generateSegment(segmentId, true)
    startJob(created)
    await refreshProject(true)
    return created
  }

  function _stopPolling() {
    pollToken += 1
    if (pollTimer !== null) {
      window.clearTimeout(pollTimer)
      pollTimer = null
    }
  }

  function startJob(nextJob: Job) {
    _stopPolling()
    job.value = nextJob
    jobBannerVisible.value = true
    pollErrors = 0
    pollTick = 0
    if (!ACTIVE_JOB_STATUSES.includes(nextJob.status)) {
      jobBannerVisible.value = true
      return
    }
    const token = pollToken
    pollTimer = window.setTimeout(() => void pollJob(token), POLL_INTERVAL)
  }

  async function pollJob(token: number) {
    if (token !== pollToken || !job.value) return
    try {
      const latest = await api.getJob(job.value.id)
      if (token !== pollToken) return
      job.value = latest
      pollErrors = 0
      pollTick += 1
      if (ACTIVE_JOB_STATUSES.includes(latest.status)) {
        if (pollTick % 2 === 1) await refreshProject(true)
        if (token !== pollToken) return
        pollTimer = window.setTimeout(() => void pollJob(token), POLL_INTERVAL)
        return
      }
      // Terminal state: refresh timeline, validation and show the outcome.
      await refreshProject(true)
      await refreshValidation()
      if (latest.status === 'completed') {
        const meta = latest.metrics ?? {}
        const modeNote = meta.mode === 'mock' ? '（Mock 测试音）' : ''
        const mixNote = meta.mix_built === false ? '；部分片段已生成，全部就绪后会自动混音' : ''
        const cacheNote = meta.cache_hits ? `，缓存命中 ${meta.cache_hits} 段` : ''
        ElMessage.success({ message: `生成完成${modeNote} · ${meta.succeeded ?? latest.total_segments} 段${cacheNote}${mixNote}`, duration: 3500 })
      }
    } catch {
      if (token !== pollToken) return
      pollErrors += 1
      if (pollErrors <= 4) {
        pollTimer = window.setTimeout(() => void pollJob(token), 1200)
      }
    }
  }

  async function cancelCurrentJob(): Promise<void> {
    if (!job.value) return
    const updated = await api.cancelJob(job.value.id)
    job.value = updated
    if (!ACTIVE_JOB_STATUSES.includes(updated.status)) {
      _stopPolling()
      await refreshProject(true)
      await refreshValidation()
    }
  }

  async function retryCurrentJob(): Promise<Job | null> {
    if (!job.value) return null
    const created = await api.retryJob(job.value.id)
    startJob(created)
    await refreshProject(true)
    return created
  }

  function dismissJobBanner() {
    jobBannerVisible.value = false
  }

  // ------------------------------------------------------------------ clip preview
  function _clearClipAudio() {
    if (clipAudio) {
      clipAudio.onended = null
      clipAudio.onerror = null
      clipAudio.pause()
      clipAudio = null
    }
  }

  function stopClipPreview() {
    const wasPreviewing = previewingSegmentId.value
    _clearClipAudio()
    previewingSegmentId.value = null
    if (wasPreviewing && playingSegmentId.value === wasPreviewing) {
      playingSegmentId.value = null
    }
  }

  async function toggleClipPreview(segment: Segment): Promise<boolean> {
    if (previewingSegmentId.value === segment.id) {
      stopClipPreview()
      return false
    }
    const previous = previewingSegmentId.value
    const wasPlayingMix = playingSegmentId.value !== null && playingSegmentId.value !== previous
    stopClipPreview()
    if (!segment.audio_url) {
      ElMessage.info('该片段尚未生成，生成后才能试听。')
      return false
    }
    const audio = new Audio(segment.audio_url)
    clipAudio = audio
    previewingSegmentId.value = segment.id
    if (!wasPlayingMix) playingSegmentId.value = segment.id
    audio.onended = () => {
      if (clipAudio !== audio) return
      clipAudio = null
      previewingSegmentId.value = null
      if (playingSegmentId.value === segment.id) playingSegmentId.value = null
    }
    audio.onerror = () => {
      if (clipAudio !== audio) return
      clipAudio = null
      previewingSegmentId.value = null
      if (playingSegmentId.value === segment.id) playingSegmentId.value = null
      ElMessage.error('试听失败，音频文件可能已被清理，请重新生成该片段。')
    }
    try {
      await audio.play()
      return true
    } catch {
      if (clipAudio === audio) {
        clipAudio = null
        previewingSegmentId.value = null
        if (playingSegmentId.value === segment.id) playingSegmentId.value = null
      }
      ElMessage.error('浏览器未能播放音频，请再次点击试听。')
      return false
    }
  }

  function setPlayingSegment(id: string | null) {
    // Never overwrite the highlight of a clip preview with mix playback.
    if (previewingSegmentId.value && id !== previewingSegmentId.value) return
    playingSegmentId.value = id
  }

  // ------------------------------------------------------------------ export
  async function exportProject(format: ExportFormat): Promise<ExportResponse> {
    exporting.value = true
    exportingFormat.value = format
    try {
      const res = await api.exportProject(project.value!.id, format)
      lastExport.value = res
      return res
    } finally {
      exporting.value = false
      exportingFormat.value = null
    }
  }

  function cleanup() {
    _stopPolling()
    stopClipPreview()
  }

  function statusLabel(status: string): string {
    return SEGMENT_STATUS_LABELS[status] ?? status
  }

  function isSegmentActive(status: string): boolean {
    return ACTIVE_SEGMENT_STATUSES.includes(status)
  }

  return {
    project,
    voices,
    loading,
    loadError,
    selectedSegmentId,
    seekNonce,
    playingSegmentId,
    previewingSegmentId,
    job,
    jobBannerVisible,
    validation,
    lastWarnings,
    exporting,
    exportingFormat,
    lastExport,
    // getters
    segments,
    orderedSegments,
    timelineSegments,
    selectedSegment,
    selectedVoice,
    voicesById,
    isJobActive,
    isBusy,
    validationIssues,
    advisories,
    currentJobSegment,
    pendingSegments,
    speakerRoles,
    // actions
    loadProject,
    refreshProject,
    refreshValidation,
    refreshVoices,
    selectSegment,
    updateSegment,
    importDialogue,
    addSegment,
    duplicateSegment,
    deleteSegment,
    moveSegment,
    bindRoleVoices,
    autoLayout,
    generateAll,
    generateSegment,
    startJob,
    cancelCurrentJob,
    retryCurrentJob,
    dismissJobBanner,
    stopClipPreview,
    toggleClipPreview,
    setPlayingSegment,
    exportProject,
    cleanup,
    statusLabel,
    isSegmentActive,
  }
})
