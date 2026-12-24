import axios, { AxiosError, type AxiosProgressEvent } from 'axios'
import type {
  AutoLayoutPayload,
  CleanupResponse,
  ExportFormat,
  ExportResponse,
  GeneratePayload,
  Health,
  ImportPayload,
  ImportResponse,
  Job,
  Project,
  ProjectDetail,
  ProjectSegmentsResponse,
  Segment,
  TimelineValidation,
  Voice,
} from '@/types'

export class ApiError extends Error {
  code: string
  status: number
  details: unknown

  constructor(message: string, code = 'unknown_error', status = 0, details: unknown = null) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.details = details
  }
}

const http = axios.create({
  baseURL: '/api',
  timeout: 180_000,
})

http.interceptors.response.use(
  (response) => response,
  (error: AxiosError<{ error?: { code?: string; message?: string; details?: unknown } }>) => {
    if (error.code === 'ECONNABORTED') {
      return Promise.reject(new ApiError('请求超时，后端处理时间较长，请稍后重试。', 'timeout', 408))
    }
    if (!error.response) {
      return Promise.reject(
        new ApiError('无法连接后端服务，请确认 FastAPI 已启动（默认 http://127.0.0.1:8000）。', 'network_error', 0),
      )
    }
    const payload = error.response.data?.error
    const message = payload?.message || `请求失败（HTTP ${error.response.status}）`
    return Promise.reject(
      new ApiError(message, payload?.code || 'http_error', error.response.status, payload?.details ?? null),
    )
  },
)

export function errorMessage(error: unknown, fallback = '操作失败，请稍后重试'): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error && error.message) return error.message
  return fallback
}

export const api = {
  // ---------------------------------------------------------------- system
  health: () => http.get<Health>('/health').then((r) => r.data),
  cleanup: () => http.post<CleanupResponse>('/maintenance/cleanup').then((r) => r.data),

  // ---------------------------------------------------------------- projects
  listProjects: () => http.get<Project[]>('/projects').then((r) => r.data),
  createProject: (payload: { name: string; description?: string }) =>
    http.post<Project>('/projects', payload).then((r) => r.data),
  getProject: (projectId: string) => http.get<ProjectDetail>(`/projects/${projectId}`).then((r) => r.data),
  updateProject: (projectId: string, payload: { name?: string; description?: string }) =>
    http.put<Project>(`/projects/${projectId}`, payload).then((r) => r.data),
  deleteProject: (projectId: string) => http.delete<void>(`/projects/${projectId}`).then(() => undefined),

  importDialogue: (projectId: string, payload: ImportPayload) =>
    http.post<ImportResponse>(`/projects/${projectId}/segments/import`, payload).then((r) => r.data),
  createSegment: (
    projectId: string,
    payload: {
      speaker_name?: string
      text: string
      voice_id?: string | null
      start_time?: number
      end_time?: number | null
      speed?: number
      volume?: number
      emotion?: string | null
      allow_overrun?: boolean
    },
  ) => http.post<Segment>(`/projects/${projectId}/segments`, payload).then((r) => r.data),
  autoLayout: (projectId: string, payload: AutoLayoutPayload) =>
    http.post<ProjectSegmentsResponse & { warnings: string[] }>(`/projects/${projectId}/auto-layout`, payload).then((r) => r.data),
  bindRoleVoices: (projectId: string, mapping: Record<string, string>) =>
    http.post<ProjectSegmentsResponse>(`/projects/${projectId}/segments/bind-voice`, { mapping }).then((r) => r.data),
  reorderSegments: (projectId: string, segmentIds: string[]) =>
    http.post<ProjectSegmentsResponse>(`/projects/${projectId}/segments/reorder`, { segment_ids: segmentIds }).then((r) => r.data),
  validateProject: (projectId: string) =>
    http.get<TimelineValidation>(`/projects/${projectId}/validate`).then((r) => r.data),
  generateProject: (projectId: string, payload: GeneratePayload = {}) =>
    http.post<Job>(`/projects/${projectId}/generate`, payload).then((r) => r.data),
  exportProject: (projectId: string, format: ExportFormat) =>
    http.post<ExportResponse>(`/projects/${projectId}/export`, { format }).then((r) => r.data),

  // ---------------------------------------------------------------- segments
  updateSegment: (
    segmentId: string,
    payload: Partial<{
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
  ) => http.put<Segment>(`/segments/${segmentId}`, payload).then((r) => r.data),
  deleteSegment: (segmentId: string) => http.delete<void>(`/segments/${segmentId}`).then(() => undefined),
  duplicateSegment: (segmentId: string) => http.post<Segment>(`/segments/${segmentId}/duplicate`).then((r) => r.data),
  generateSegment: (segmentId: string, force = true) =>
    http.post<Job>(`/segments/${segmentId}/generate`, { force }).then((r) => r.data),

  // ---------------------------------------------------------------- voices
  listVoices: () => http.get<Voice[]>('/voices').then((r) => r.data),
  cloneVoice: (form: FormData, onProgress?: (percent: number) => void) =>
    http
      .post<Voice>('/voices/clone', form, {
        timeout: 300_000,
        onUploadProgress: (event: AxiosProgressEvent) => {
          if (onProgress && event.total) {
            onProgress(Math.min(99, Math.round((event.loaded / event.total) * 100)))
          }
        },
      })
      .then((r) => r.data),
  updateVoice: (voiceId: string, payload: { name?: string; description?: string; reference_text?: string }) =>
    http.put<Voice>(`/voices/${voiceId}`, payload).then((r) => r.data),
  deleteVoice: (voiceId: string) => http.delete<void>(`/voices/${voiceId}`).then(() => undefined),

  // ---------------------------------------------------------------- jobs
  getJob: (jobId: string) => http.get<Job>(`/jobs/${jobId}`).then((r) => r.data),
  cancelJob: (jobId: string) => http.post<Job>(`/jobs/${jobId}/cancel`).then((r) => r.data),
  retryJob: (jobId: string) => http.post<Job>(`/jobs/${jobId}/retry`).then((r) => r.data),
}

export default api
