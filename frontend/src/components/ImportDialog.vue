<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { DocumentAdd, MagicStick, WarningFilled } from '@element-plus/icons-vue'
import { errorMessage } from '@/api/client'
import { SAMPLE_DIALOGUE } from '@/constants'
import { useProjectStore } from '@/stores/project'
import { parseTime } from '@/utils/time'
import type { ImportResponse } from '@/types'

const props = defineProps<{
  modelValue: boolean
  segmentCount: number
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'imported', result: ImportResponse): void
}>()

const store = useProjectStore()

const text = ref('')
const autoLayout = ref(true)
const totalInput = ref('')
const gap = ref(0.15)
const replaceExisting = ref(false)
const submitting = ref(false)
const localError = ref<string | null>(null)

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const lineCount = computed(() => text.value.split(/\r?\n/).filter((line) => line.trim()).length)
const charCount = computed(() => text.value.length)

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      text.value = ''
      autoLayout.value = true
      totalInput.value = ''
      gap.value = 0.15
      replaceExisting.value = false
      localError.value = null
      submitting.value = false
    }
  },
)

function fillSample() {
  text.value = SAMPLE_DIALOGUE
  localError.value = null
}

async function submit() {
  if (submitting.value) return
  localError.value = null
  const raw = text.value.trim()
  if (!raw) {
    localError.value = '请粘贴至少一行对话文本。'
    return
  }
  let total: number | null = null
  if (autoLayout.value && totalInput.value.trim()) {
    total = parseTime(totalInput.value)
    if (total === null || total <= 0) {
      localError.value = '总时长格式不正确，请输入 mm:ss.SSS（如 00:30.000）或大于 0 的秒数。'
      return
    }
  }
  submitting.value = true
  try {
    const res = await store.importDialogue({
      text: raw,
      replace_existing: props.segmentCount > 0 ? replaceExisting.value : false,
      auto_layout: autoLayout.value,
      total_duration: total,
      gap: gap.value,
    })
    emit('imported', res)
    visible.value = false
    if (res.warnings?.length) {
      ElMessage.warning({ message: `已导入 ${res.parsed_count} 段，但有 ${res.warnings.length} 条排布提醒，请查看页面上方提示。`, duration: 4500 })
    } else {
      ElMessage.success(`已拆分并导入 ${res.parsed_count} 个片段`)
    }
  } catch (err) {
    localError.value = errorMessage(err, '导入失败，请检查文本内容')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <el-dialog v-model="visible" title="导入对话文本" width="700px" :close-on-click-modal="!submitting" :show-close="!submitting" append-to-body>
    <div class="import-dialog">
      <p class="dialog-lead">
        每行自动拆分为一个片段。支持 <code>角色名：台词</code>（中英文冒号均可）；没有角色前缀的行会作为「旁白」处理。
      </p>

      <div class="editor-head">
        <label class="field-label">对话内容</label>
        <button class="link-btn" type="button" data-testid="import-fill-sample" @click="fillSample">
          <el-icon><MagicStick /></el-icon>填入 5 段示例对话
        </button>
      </div>
      <el-input
        v-model="text"
        type="textarea"
        :rows="9"
        resize="vertical"
        maxlength="30000"
        placeholder="小明：你今天去哪里了？&#10;小红：我去图书馆看书了。&#10;小明：那我们晚上一起吃饭吧。&#10;（没有角色名时，整行会作为旁白）"
        data-testid="import-textarea"
      />
      <div class="counter-row">
        <span class="section-hint">已识别 {{ lineCount }} 个非空行 · {{ charCount }} / 30000 字</span>
        <span class="section-hint">角色名最多 16 个字符，台词最长 2000 字</span>
      </div>

      <div class="option-card">
        <div class="option-row">
          <div>
            <div class="option-title">按总时长自动排布</div>
            <div class="option-desc">开启后可按总时长按文字长度分配；不填总时长则按每段台词自然时长排布并留出间隔。</div>
          </div>
          <el-switch v-model="autoLayout" data-testid="import-auto-layout" />
        </div>
        <div v-if="autoLayout" class="option-grid">
          <div class="option-field">
            <label class="field-label">总时长（可选）</label>
            <el-input v-model="totalInput" placeholder="例如 00:30.000 或 30" clearable data-testid="import-total" />
          </div>
          <div class="option-field">
            <label class="field-label">片段间隔（秒）</label>
            <el-input-number v-model="gap" :min="0" :max="10" :step="0.05" :precision="2" controls-position="right" style="width: 100%" />
          </div>
        </div>
        <div v-else class="option-grid is-single">
          <div class="option-field">
            <label class="field-label">片段间隔（秒）</label>
            <el-input-number v-model="gap" :min="0" :max="10" :step="0.05" :precision="2" controls-position="right" style="width: 100%" />
          </div>
        </div>
        <el-checkbox v-if="segmentCount > 0" v-model="replaceExisting" class="replace-check" data-testid="import-replace">
          替换现有 {{ segmentCount }} 个片段（取消勾选则追加到时间轴末尾）
        </el-checkbox>
      </div>

      <div v-if="localError" class="dialog-error" role="alert" data-testid="import-error">
        <el-icon><WarningFilled /></el-icon><span>{{ localError }}</span>
      </div>
    </div>

    <template #footer>
      <div class="dialog-footer">
        <el-button :disabled="submitting" @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="import-submit" @click="submit">
          <el-icon v-if="!submitting" style="margin-right: 5px"><DocumentAdd /></el-icon>拆分并导入
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.dialog-lead {
  margin: 0 0 16px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-2);
}
.dialog-lead code {
  padding: 1px 6px;
  border-radius: 5px;
  background: rgba(245, 180, 92, 0.12);
  color: var(--accent-strong);
  font-family: var(--font-mono);
  font-size: 12px;
}
.editor-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}
.field-label {
  font-size: 12px;
  font-weight: 650;
  color: var(--text-2);
  letter-spacing: 0.02em;
}
.counter-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 6px;
}
.option-card {
  margin-top: 14px;
  padding: 13px 14px;
  border-radius: 14px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.025);
}
.option-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}
.option-title {
  font-size: 13px;
  font-weight: 650;
  color: var(--text);
}
.option-desc {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.55;
}
.option-grid {
  display: grid;
  grid-template-columns: 1.25fr 1fr;
  gap: 12px;
  margin-top: 12px;
}
.option-grid.is-single {
  grid-template-columns: 1fr 1fr;
}
.option-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.replace-check {
  margin-top: 10px;
  height: auto;
}
.dialog-error {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin-top: 12px;
  padding: 9px 11px;
  border-radius: 10px;
  background: rgba(255, 120, 120, 0.1);
  border: 1px solid rgba(255, 120, 120, 0.24);
  color: #ffb4b4;
  font-size: 12.5px;
  line-height: 1.55;
}
.dialog-error .el-icon {
  margin-top: 2px;
  flex-shrink: 0;
}
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
@media (max-width: 560px) {
  .option-grid,
  .option-grid.is-single {
    grid-template-columns: 1fr;
  }
}
</style>
