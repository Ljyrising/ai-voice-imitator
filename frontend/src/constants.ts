export const EMOTION_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'neutral', label: '自然' },
  { value: 'gentle', label: '温柔' },
  { value: 'cheerful', label: '愉快' },
  { value: 'sad', label: '低落' },
  { value: 'calm', label: '平静' },
  { value: 'excited', label: '兴奋' },
  { value: 'whisper', label: '轻声' },
]

export const SEGMENT_STATUS_LABELS: Record<string, string> = {
  draft: '未生成',
  queued: '排队中',
  generating: '生成中',
  ready: '已生成',
  stale: '待更新',
  failed: '失败',
  cancelled: '已取消',
}

export const JOB_STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  preprocessing: '预处理中',
  generating: '生成中',
  mixing: '混音中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

export const ACTIVE_JOB_STATUSES = ['queued', 'preprocessing', 'generating', 'mixing']
export const ACTIVE_SEGMENT_STATUSES = ['queued', 'generating']

export const SAMPLE_DIALOGUE = `小明：你今天去哪里了？
小红：我去图书馆看书了。
小明：那我们晚上一起吃饭吧。
小红：好呀，六点半在老地方见。
小明：不见不散，记得带上你借的那本书。`
