<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Timer, WarningFilled } from '@element-plus/icons-vue'
import { errorMessage } from '@/api/client'
import { useProjectStore } from '@/stores/project'
import { formatTime, parseTime } from '@/utils/time'

const props = defineProps<{
  modelValue: boolean
  count: number
  currentTotal: number
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'applied', warnings: string[]): void
}>()

const store = useProjectStore()
const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})
const totalInput = ref('00:10.000')
const gap = ref(0)
const submitting = ref(false)
const localError = ref<string | null>(null)

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      totalInput.value = formatTime(props.currentTotal || Math.max(5, props.count * 2.2))
      gap.value = 0
      localError.value = null
      submitting.value = false
    }
  },
)

const parsed = computed(() => parseTime(totalInput.value))
const preview = computed(() => {
  const total = parsed.value
  if (total === null || total <= 0) return null
  const minTotal = gap.value * Math.max(0, props.count - 1) + 0.8 * props.count
  return { total, feasible: total >= minTotal, minTotal }
})

async function submit() {
  if (submitting.value) return
  localError.value = null
  const total = parseTime(totalInput.value)
  if (total === null || total <= 0) {
    localError.value = '请输入有效的总时长，例如 00:30.000 或 30。'
    return
  }
  submitting.value = true
  try {
    const warnings = await store.autoLayout({ total_duration: total, gap: gap.value, min_duration: 0.8 })
    emit('applied', warnings)
    visible.value = false
    ElMessage.success(warnings.length ? `已按 ${formatTime(total)} 重新排布，有 ${warnings.length} 条时长提醒` : `已按总时长 ${formatTime(total)} 重新排布`)
  } catch (err) {
    localError.value = errorMessage(err, '自动排布失败')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <el-dialog v-model="visible" title="按总时长自动排布" width="520px" append-to-body>
    <div class="layout-dialog">
      <p class="dialog-desc">
        输入整段对话的总时长，系统会按每段文字量比例分配时间（每段至少 0.8 秒）。已生成片段的时长会失效，需要重新生成。
      </p>

      <div class="field-block">
        <label class="field-label">总时长</label>
        <el-input v-model="totalInput" size="large" placeholder="例如 00:30.000 或 30" data-testid="autolayout-total" @keyup.enter="submit">
          <template #prefix><el-icon><Timer /></el-icon></template>
        </el-input>
        <div class="field-hint">支持 <code>mm:ss.SSS</code> 或秒数；{{ count }} 个片段</div>
      </div>

      <div class="field-block">
        <label class="field-label">片段之间的间隔（秒）</label>
        <el-input-number v-model="gap" :min="0" :max="10" :step="0.05" :precision="2" controls-position="right" style="width: 180px" />
        <div class="field-hint">间隔也计入总时长，并会在最终音频中保留为静音。</div>
      </div>

      <div v-if="preview" class="preview-box" :class="{ 'is-bad': !preview.feasible }">
        <span v-if="preview.feasible">
          预计每段平均 <b class="mono">{{ ((preview.total - gap * Math.max(0, count - 1)) / Math.max(1, count)).toFixed(2) }}s</b>；若某段文字过长，生成时会提示需要延长时间。
        </span>
        <span v-else>
          <el-icon><WarningFilled /></el-icon>
          时长不足：{{ count }} 段至少需要 <b class="mono">{{ preview.minTotal.toFixed(2) }}s</b>（含间隔），请增大总时长或减小间隔。
        </span>
      </div>

      <div v-if="localError" class="dialog-error" role="alert">
        <el-icon><WarningFilled /></el-icon><span>{{ localError }}</span>
      </div>
    </div>
    <template #footer>
      <div class="dialog-footer">
        <el-button :disabled="submitting" @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" :disabled="!!preview && !preview.feasible" data-testid="autolayout-submit" @click="submit">
          重新排布
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.dialog-desc {
  margin: 0 0 16px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-2);
}
.field-block {
  margin-bottom: 16px;
}
.field-label {
  display: block;
  margin-bottom: 6px;
  font-size: 12.5px;
  font-weight: 650;
  color: var(--text);
}
.field-hint {
  margin-top: 5px;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.6;
}
.field-hint code {
  padding: 1px 5px;
  border-radius: 4px;
  background: rgba(245, 180, 92, 0.12);
  color: var(--accent-strong);
  font-family: var(--font-mono);
  font-size: 11px;
}
.preview-box {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 10px 12px;
  border-radius: 11px;
  border: 1px solid rgba(89, 214, 195, 0.2);
  background: rgba(89, 214, 195, 0.06);
  color: #b9e8e0;
  font-size: 12px;
  line-height: 1.65;
}
.preview-box.is-bad {
  border-color: rgba(255, 120, 120, 0.28);
  background: rgba(255, 120, 120, 0.08);
  color: #ffb4b4;
}
.preview-box b {
  color: inherit;
}
.preview-box .el-icon {
  vertical-align: -2px;
  margin-right: 4px;
}
.dialog-error {
  display: flex;
  gap: 7px;
  margin-top: 12px;
  padding: 9px 11px;
  border-radius: 10px;
  background: rgba(255, 120, 120, 0.1);
  border: 1px solid rgba(255, 120, 120, 0.24);
  color: #ffb4b4;
  font-size: 12.5px;
}
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
