<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { CircleCheckFilled, CircleCloseFilled, Close, Loading, RefreshRight, WarningFilled } from '@element-plus/icons-vue'
import { errorMessage } from '@/api/client'
import { ACTIVE_JOB_STATUSES } from '@/constants'
import { useProjectStore } from '@/stores/project'

const store = useProjectStore()
const cancelling = ref(false)
const retrying = ref(false)

const job = computed(() => store.job)
const visible = computed(() => !!store.job && store.jobBannerVisible)
const active = computed(() => !!job.value && ACTIVE_JOB_STATUSES.includes(job.value.status))
const completed = computed(() => job.value?.status === 'completed')
const failed = computed(() => job.value?.status === 'failed')
const cancelled = computed(() => job.value?.status === 'cancelled')
const canRetry = computed(() => failed.value || cancelled.value)
const mode = computed(() => (job.value?.metrics?.mode === 'mock' || job.value?.provider === 'mock' ? 'mock' : 'real'))
const tone = computed(() => {
  if (active.value) return 'active'
  if (completed.value) return 'done'
  if (cancelled.value) return 'cancelled'
  return 'failed'
})
const title = computed(() => {
  if (active.value) return job.value?.current_step || '任务运行中'
  if (completed.value) return '生成完成'
  if (cancelled.value) return '任务已取消'
  return '生成失败'
})
const currentSpeaker = computed(() => store.currentJobSegment?.speaker_name ?? null)
const progress = computed(() => Math.max(0, Math.min(100, Math.round(job.value?.progress ?? 0))))
const elapsed = computed(() => {
  const sec = job.value?.metrics?.elapsed_seconds
  return typeof sec === 'number' ? sec.toFixed(1) : null
})
const successCount = computed(() => job.value?.metrics?.succeeded ?? job.value?.total_segments ?? 0)
const failedCount = computed(() => job.value?.metrics?.failed ?? job.value?.failed_segment_ids.length ?? 0)
const cacheHits = computed(() => job.value?.metrics?.cache_hits ?? 0)
const mixBuilt = computed(() => job.value?.metrics?.mix_built === true)
const totalForBar = computed(() => job.value?.total_segments ?? 0)

async function onCancel() {
  if (cancelling.value) return
  cancelling.value = true
  try {
    await store.cancelCurrentJob()
  } catch (err) {
    ElMessage.error(errorMessage(err, '取消任务失败'))
  } finally {
    cancelling.value = false
  }
}

async function onRetry() {
  if (retrying.value) return
  retrying.value = true
  try {
    const created = await store.retryCurrentJob()
    if (!created) ElMessage.info('没有可重试的任务')
  } catch (err) {
    ElMessage.error(errorMessage(err, '重试任务失败'))
  } finally {
    retrying.value = false
  }
}
</script>

<template>
  <Transition name="fade">
    <section
      v-if="visible && job"
      class="job-banner"
      :class="[`is-${tone}`, { 'is-mock': mode === 'mock' }]"
      role="status"
      aria-live="polite"
      data-testid="job-banner"
      :data-status="job.status"
    >
      <div class="jb-icon" aria-hidden="true">
        <el-icon v-if="active" class="spin" :size="20"><Loading /></el-icon>
        <el-icon v-else-if="completed" :size="21"><CircleCheckFilled /></el-icon>
        <el-icon v-else-if="failed" :size="21"><CircleCloseFilled /></el-icon>
        <el-icon v-else :size="21"><WarningFilled /></el-icon>
      </div>

      <div class="jb-main">
        <div class="jb-row">
          <strong class="jb-title">{{ title }}</strong>
          <span v-if="active" class="jb-meta">
            <template v-if="totalForBar > 0">
              第 {{ Math.min(job.current_segment_index + 1, totalForBar) }}/{{ totalForBar }} 段
            </template>
            <template v-if="currentSpeaker"> · {{ currentSpeaker }}</template>
          </span>
          <span v-if="mode === 'mock'" class="jb-tag">Mock 测试音</span>
          <span v-if="job.retry_of" class="jb-tag is-neutral">重试任务</span>
        </div>

        <div v-if="active" class="jb-progress" role="progressbar" :aria-valuenow="progress" aria-valuemin="0" aria-valuemax="100">
          <div class="jb-bar" :style="{ width: `${Math.max(4, progress)}%` }" />
        </div>

        <p v-if="failed && job.error_message" class="jb-message is-error" data-testid="job-error">{{ job.error_message }}</p>
        <p v-else-if="cancelled" class="jb-message">
          {{ job.error_message || '任务已取消' }}；已经生成成功的片段会被保留，可点击重试继续未完成部分。
        </p>
        <p v-else-if="completed" class="jb-message" data-testid="job-success">
          共 {{ successCount }} 段已生成<span v-if="elapsed"> · 用时 {{ elapsed }} 秒</span><span v-if="cacheHits"> · 缓存命中 {{ cacheHits }} 段</span>
          <template v-if="!mixBuilt"> · 全部片段就绪后生成完整混音</template>
        </p>
        <p v-else class="jb-message">
          正在按时间轴生成语音，可继续查看进度；离开页面不会中断后台任务。
        </p>
      </div>

      <div class="jb-actions">
        <span v-if="active" class="jb-percent mono" data-testid="job-progress">{{ progress }}%</span>
        <el-button v-if="active" size="small" :loading="cancelling" data-testid="job-cancel" @click="onCancel">取消任务</el-button>
        <el-button v-if="canRetry" type="primary" size="small" :loading="retrying" data-testid="job-retry" @click="onRetry">
          <el-icon style="margin-right: 4px"><RefreshRight /></el-icon>重试
        </el-button>
        <button v-if="!active" class="icon-btn" type="button" aria-label="关闭任务提示" data-testid="job-dismiss" @click="store.dismissJobBanner()">
          <el-icon><Close /></el-icon>
        </button>
      </div>
    </section>
  </Transition>
</template>

<style scoped>
.job-banner {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 13px 16px;
  margin-bottom: 14px;
  border-radius: 16px;
  border: 1px solid var(--line-strong);
  background: linear-gradient(135deg, rgba(24, 33, 50, 0.96), rgba(16, 22, 35, 0.96));
  box-shadow: 0 16px 38px rgba(0, 0, 0, 0.24);
  animation: rise-in 0.25s ease both;
}
.job-banner.is-active {
  border-color: rgba(108, 198, 255, 0.3);
  background: linear-gradient(135deg, rgba(28, 40, 62, 0.96), rgba(16, 23, 37, 0.96));
}
.job-banner.is-done {
  border-color: rgba(89, 214, 195, 0.3);
  background: linear-gradient(135deg, rgba(20, 42, 46, 0.9), rgba(14, 24, 32, 0.96));
}
.job-banner.is-failed {
  border-color: rgba(255, 120, 120, 0.36);
  background: linear-gradient(135deg, rgba(48, 24, 30, 0.88), rgba(20, 18, 27, 0.96));
}
.job-banner.is-cancelled {
  border-color: rgba(245, 180, 92, 0.3);
}
.jb-icon {
  flex-shrink: 0;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: rgba(255, 255, 255, 0.06);
  color: var(--sky);
}
.is-done .jb-icon {
  color: var(--teal);
  background: rgba(89, 214, 195, 0.12);
}
.is-failed .jb-icon {
  color: #ff9c9c;
  background: rgba(255, 120, 120, 0.12);
}
.is-cancelled .jb-icon {
  color: var(--accent);
  background: rgba(245, 180, 92, 0.12);
}
.jb-main {
  flex: 1;
  min-width: 0;
}
.jb-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  line-height: 1.5;
}
.jb-title {
  font-size: 13.5px;
  font-weight: 700;
  color: var(--text);
}
.jb-meta {
  font-size: 12px;
  color: var(--text-2);
}
.jb-tag {
  padding: 1px 7px;
  border-radius: 5px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--accent-strong);
  background: rgba(245, 180, 92, 0.14);
}
.jb-tag.is-neutral {
  color: var(--muted);
  background: rgba(255, 255, 255, 0.07);
}
.jb-progress {
  position: relative;
  height: 6px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.09);
  margin: 8px 0 7px;
  overflow: hidden;
}
.jb-bar {
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #4c9ee8, var(--sky), var(--accent));
  background-size: 200% 100%;
  animation: bar-shimmer 1.8s linear infinite;
  transition: width 0.35s ease;
}
@keyframes bar-shimmer {
  from { background-position: 100% 0; }
  to { background-position: -100% 0; }
}
.jb-message {
  margin: 5px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-2);
  word-break: break-word;
}
.jb-message.is-error {
  color: #ffc0c0;
  margin-top: 6px;
}
.jb-actions {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-shrink: 0;
}
.jb-percent {
  font-size: 12px;
  font-weight: 600;
  color: var(--sky);
  margin-right: 3px;
}
.el-button--small {
  padding: 7px 11px;
}

@media (max-width: 720px) {
  .job-banner {
    flex-wrap: wrap;
  }
  .jb-actions {
    width: 100%;
    justify-content: flex-end;
    padding-left: 46px;
  }
  .jb-percent {
    margin-right: auto;
  }
}
</style>
