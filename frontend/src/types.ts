export type VoiceType = 'preset' | 'cloned'
export type JobStatus = 'queued' | 'preprocessing' | 'generating' | 'mixing' | 'completed' | 'failed' | 'cancelled'
export type SegmentStatus = 'draft' | 'queued' | 'generating' | 'ready' | 'stale' | 'failed' | 'cancelled'
export type ExportFormat = 'mp3' | 'wav' | 'srt' | 'all'

export interface Project {
  id: string
  name: string
  description: string
  total_duration: number
  latest_mix_asset_id: string | null
  created_at: string
  updated_at: string
  segment_count: number
  ready_count: number
  latest_mix_url: string | null
}

export interface Segment {
  id: string
  project_id: string
  speaker_name: string
  text: string
  voice_id: string | null
  start_time: number
  end_time: number
  speed: number
  volume: number
  emotion: string | null
  allow_overrun: boolean
  sort_order: number
  status: SegmentStatus
  generated_audio_path: string | null
  actual_duration: number | null
  error_message: string | null
  generation_meta: Record<string, unknown> | null
  created_at: string
  updated_at: string
  audio_url: string | null
}

export interface Voice {
  id: string
  name: string
  type: VoiceType
  description: string
  scenario: string
  reference_text: string
  consent_confirmed: boolean
  delete_original_after_generation: boolean
  sample_duration: number
  created_at: string
  preview_url: string | null
  warnings: string[]
}

export interface Job {
  id: string
  project_id: string
  status: JobStatus
  progress: number
  current_step: string
  error_message: string | null
  job_type: 'project' | 'segment' | string
  target_segment_ids: string[]
  failed_segment_ids: string[]
  current_segment_id: string | null
  current_segment_index: number
  total_segments: number
  provider: string
  result_asset_id: string | null
  metrics: {
    provider?: string
    model?: string
    mode?: 'mock' | 'real'
    elapsed_seconds?: number
    total_segments?: number
    succeeded?: number
    failed?: number
    cache_hits?: number
    mix_built?: boolean
    segments?: Array<Record<string, unknown>>
  } | null
  retry_of: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  step_label: string | null
}

export interface ProjectDetail extends Project {
  segments: Segment[]
  latest_job: Job | null
}

export interface AssetFile {
  id: string
  project_id: string
  kind: string
  format: string
  duration: number
  file_size: number
  filename: string
  created_at: string
  download_url: string | null
  inline_url: string | null
}

export interface ExportResponse {
  project_id: string
  project_name: string
  files: AssetFile[]
}

export interface GeneratePayload {
  segment_ids?: string[]
  force?: boolean
}

export interface ImportPayload {
  text: string
  replace_existing?: boolean
  auto_layout?: boolean
  total_duration?: number | null
  gap?: number
  default_voice_id?: string
  role_voice_map?: Record<string, string>
}

export interface ImportResponse {
  project: Project
  segments: Segment[]
  warnings: string[]
  parsed_count: number
}

export interface ProjectSegmentsResponse {
  project: Project
  segments: Segment[]
  warnings: string[]
}

export interface AutoLayoutPayload {
  total_duration: number
  gap?: number
  min_duration?: number
}

export interface FitAdvisory {
  segment_id: string
  natural_duration: number
  target_duration: number
  expected_rate: number
  feasible: boolean
  suggested_min_duration: number | null
  message: string | null
}

export interface ValidationIssue {
  segment_id: string | null
  code: string
  message: string
  previous_segment_id?: string | null
}

export interface TimelineValidation {
  valid: boolean
  issues: ValidationIssue[]
  advisories: FitAdvisory[]
  total_duration: number
}

export interface Health {
  status: 'ok' | 'degraded'
  app: string
  version: string
  provider: string
  provider_name: string
  provider_ready: boolean
  is_mock: boolean
  model_loaded: boolean
  ffmpeg: { available: boolean; version: string | null }
  ffprobe: { available: boolean; version: string | null }
  redis: { configured: boolean; available: boolean; message: string }
  gpu: {
    available: boolean
    name: string | null
    memory_total_mb: number | null
    torch_version: string | null
    cuda_version: string | null
    message: string
  }
  asr: {
    enabled: boolean
    available: boolean
    model: string
    device: string
    compute_type: string
    loaded: boolean
    message: string
  }
  task_backend: string
  warnings: string[]
  capabilities: {
    mock?: boolean
    real_voice_clone?: boolean
    export_formats?: string[]
    preset_voice_count?: number
    max_upload_mb?: number
    speed_range?: [number, number]
    atempo_range?: [number, number]
  }
  timestamp: string
}

export interface CleanupResponse {
  removed_files: number
  removed_dirs: number
  removed_bytes: number
}
