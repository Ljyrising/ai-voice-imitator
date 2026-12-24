<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  CircleCheckFilled,
  Delete,
  Finished,
  Lock,
  Microphone,
  UploadFilled,
  VideoPause,
  VideoPlay,
  WarningFilled,
} from '@element-plus/icons-vue'
import { api, errorMessage } from '@/api/client'
import { useProjectStore } from '@/stores/project'
import { useVoicePreview } from '@/composables/useVoicePreview'
import { formatBytes } from '@/utils/time'
import type { Voice } from '@/types'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'created', voice: Voice): void
}>()

const store = useProjectStore()
const { playingId, toggle, stop } = useVoicePreview()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const step = ref<1 | 2>(1)
const name = ref('')
const file = ref<File | null>(null)
const consent = ref(false)
const deleteOriginal = ref(true)
const uploadPercent = ref(0)
const submitting = ref(false)
const savingText = ref(false)
const localError = ref<string | null>(null)
const dragging = ref(false)
const createdVoice = ref<Voice | null>(null)
const refText = ref('')
const warnings = ref<string[]>([])
const emittedCreated = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)

const MAX_BYTES = 30 * 1024 * 1024
const previewing = computed(() => !!createdVoice.value && playingId.value === createdVoice.value.id)
const beforeUpload = computed(() => step.value === 1)

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      step.value = 1
      name.value = ''
      file.value = null
      consent.value = false
      deleteOriginal.value = true
      uploadPercent.value = 0
      submitting.value = false
      savingText.value = false
      localError.value = null
      dragging.value = false
      createdVoice.value = null
      refText.value = ''
      warnings.value = []
      emittedCreated.value = false
      stop()
    } else {
      stop()
      // The voice was already created server-side after step 1; let the parent know
      // even if the user closed the dialog before clicking "完成".
      if (createdVoice.value && !emittedCreated.value) {
        emittedCreated.value = true
        emit('created', createdVoice.value)
      }
    }
  },
)

function openPicker() {
  if (submitting.value) return
  fileInput.value?.click()
}

function validateAndSetFile(next: File | null | undefined) {
  localError.value = null
  if (!next) return
  const ext = next.name.toLowerCase().split('.').pop() ?? ''
  if (!['mp3', 'wav', 'm4a'].includes(ext)) {
    localError.value = '仅支持 MP3、WAV 或 M4A 音频文件；系统会用 ffprobe 校验真实格式。'
    return
  }
  if (next.size > MAX_BYTES) {
    localError.value = `文件大小 ${formatBytes(next.size)} 超过 30 MB 上限，请裁剪或压缩后重试。`
    return
  }
  if (next.size === 0) {
    localError.value = '所选文件为空，请重新选择。'
    return
  }
  file.value = next
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  validateAndSetFile(input.files?.[0])
  input.value = ''
}

function onDrop(event: DragEvent) {
  dragging.value = false
  if (submitting.value) return
  validateAndSetFile(event.dataTransfer?.files?.[0])
}

function removeFile() {
  file.value = null
  localError.value = null
}

async function submitUpload() {
  if (submitting.value) return
  localError.value = null
  const cleanName = name.value.trim()
  if (!cleanName) {
    localError.value = '请先给这个音色起个名字。'
    return
  }
  if (!file.value) {
    localError.value = '请选择一段 5～60 秒的 MP3、WAV 或 M4A 人声参考音频（推荐 8～15 秒）。'
    return
  }
  if (!consent.value) {
    localError.value = '必须勾选授权确认：“我确认该声音属于我本人，或已获得声音权利人的明确授权。”否则不能创建克隆音色。'
    return
  }
  const form = new FormData()
  form.append('name', cleanName)
  form.append('consent_confirmed', 'true')
  form.append('delete_original', deleteOriginal.value ? 'true' : 'false')
  form.append('reference_text', '')
  form.append('file', file.value, file.value.name)
  submitting.value = true
  uploadPercent.value = 0
  try {
    const voice = await api.cloneVoice(form, (percent) => {
      uploadPercent.value = percent
    })
    uploadPercent.value = 100
    createdVoice.value = voice
    refText.value = voice.reference_text || ''
    warnings.value = voice.warnings || []
    step.value = 2
    await store.refreshVoices()
  } catch (err) {
    localError.value = errorMessage(err, '创建克隆音色失败，请稍后重试')
  } finally {
    submitting.value = false
  }
}

async function togglePreview() {
  const voice = createdVoice.value
  if (!voice) return
  const ok = await toggle(voice.id, voice.preview_url)
  if (!ok) ElMessage.error('参考音频试听失败')
}

async function saveAndFinish() {
  const voice = createdVoice.value
  if (!voice || savingText.value) return
  savingText.value = true
  localError.value = null
  try {
    let finalVoice = voice
    const text = refText.value.trim()
    if (text !== (voice.reference_text || '')) {
      finalVoice = await api.updateVoice(voice.id, { reference_text: text })
    }
    await store.refreshVoices()
    createdVoice.value = finalVoice
    emittedCreated.value = true
    emit('created', finalVoice)
    stop()
    visible.value = false
    ElMessage.success('自定义音色已保存，可以在片段中选用。')
  } catch (err) {
    localError.value = errorMessage(err, '保存参考文本失败')
  } finally {
    savingText.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="step === 1 ? '克隆我的音色' : '确认识别出的参考文本'"
    width="640px"
    :close-on-click-modal="false"
    :show-close="!submitting"
    append-to-body
    class="clone-dialog"
  >
    <div class="clone-body" data-testid="voice-clone-dialog">
      <div class="step-strip" aria-hidden="true">
        <div class="step-item" :class="{ 'is-active': step === 1, 'is-done': step === 2 }">
          <span class="step-num">1</span><span>上传并验证</span>
        </div>
        <span class="step-line" :class="{ 'is-done': step === 2 }" />
        <div class="step-item" :class="{ 'is-active': step === 2 }">
          <span class="step-num">2</span><span>确认参考文本</span>
        </div>
      </div>

      <!-- Step 1: upload -->
      <template v-if="step === 1">
        <div class="privacy-note">
          <el-icon><Lock /></el-icon>
          <span>
            声音只在本机处理。系统保存的是<strong>处理后的参考音频和参考文本</strong>，不是把声音训练成一个独立模型；不会上传到第三方云服务。
          </span>
        </div>

        <div class="field-block">
          <label class="field-label">音色名称</label>
          <el-input v-model="name" maxlength="60" show-word-limit placeholder="例如：我的旁白声线" data-testid="clone-name-input" />
        </div>

        <div class="field-block">
          <label class="field-label">参考音频</label>
          <input
            ref="fileInput"
            type="file"
            accept=".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4"
            class="file-input"
            data-testid="clone-file-input"
            @change="onFileChange"
          />
          <div
            v-if="!file"
            class="dropzone"
            :class="{ 'is-dragging': dragging }"
            role="button"
            tabindex="0"
            data-testid="clone-dropzone"
            @click="openPicker"
            @keydown.enter.prevent="openPicker"
            @keydown.space.prevent="openPicker"
            @dragover.prevent="dragging = true"
            @dragleave.prevent="dragging = false"
            @drop.prevent="onDrop"
          >
            <span class="drop-icon"><el-icon :size="24"><UploadFilled /></el-icon></span>
            <div class="drop-title">点击选择，或把音频拖到这里</div>
            <div class="drop-desc">MP3 / WAV / M4A · 单个文件不超过 30 MB · 时长 5～60 秒（推荐 8～15 秒清晰人声）</div>
          </div>
          <div v-else class="file-chip">
            <span class="file-icon"><el-icon><Microphone /></el-icon></span>
            <div class="file-info">
              <div class="file-name">{{ file.name }}</div>
              <div class="file-meta">{{ formatBytes(file.size) }} · 等待上传校验</div>
            </div>
            <button class="icon-btn is-danger" type="button" aria-label="移除已选文件" :disabled="submitting" @click="removeFile">
              <el-icon><Delete /></el-icon>
            </button>
          </div>
          <div class="field-hint">
            上传后会校验真实媒体格式，自动转单声道、去首尾长静音、选取最清晰片段并做响度标准化，再用本地 faster-whisper 识别参考文本。超过 15 秒时自动选取最清晰的片段。
          </div>
        </div>

        <div class="field-block">
          <el-checkbox v-model="consent" data-testid="clone-consent">
            我确认该声音属于我本人，或已获得声音权利人的明确授权。
          </el-checkbox>
          <div class="consent-warning">不得上传明星、主播、影视角色或其他未经授权的真实人物声音，不得用于冒充他人或伪造身份。</div>
        </div>

        <div class="field-block">
          <el-checkbox v-model="deleteOriginal" data-testid="clone-delete-original">
            处理完成后立即删除原始上传文件（隐私选项，推荐）
          </el-checkbox>
          <div class="field-hint">仅保留处理后的参考片段；若取消勾选，原始上传会随该音色一并保存，并在删除音色时清理。</div>
        </div>

        <div v-if="submitting" class="upload-progress" data-testid="clone-upload-progress">
          <div class="upload-progress-head">
            <span>{{ uploadPercent >= 100 ? '上传完成，正在预处理与识别…' : '正在上传…' }}</span>
            <span class="mono">{{ uploadPercent }}%</span>
          </div>
          <div class="upload-bar"><div class="upload-bar-fill" :style="{ width: `${Math.max(3, uploadPercent)}%` }" /></div>
        </div>

        <div v-if="localError" class="dialog-error" role="alert" data-testid="clone-error">
          <el-icon><WarningFilled /></el-icon><span>{{ localError }}</span>
        </div>
      </template>

      <!-- Step 2: recognized text -->
      <template v-else-if="createdVoice">
        <div class="created-card" data-testid="clone-step2">
          <div class="created-avatar">{{ createdVoice.name.slice(0, 1) }}</div>
          <div class="created-info">
            <div class="created-name">{{ createdVoice.name }} <span class="voice-kind">自定义克隆</span></div>
            <div class="created-meta">参考片段 {{ createdVoice.sample_duration.toFixed(1) }}s · 已做去静音与响度标准化</div>
          </div>
          <button class="btn-ghost btn-small is-accent" type="button" data-testid="clone-preview" @click="togglePreview">
            <el-icon><VideoPause v-if="previewing" /><VideoPlay v-else /></el-icon>{{ previewing ? '停止试听' : '试听参考音频' }}
          </button>
        </div>

        <div v-if="warnings.length" class="clone-warnings">
          <div v-for="(w, i) in warnings" :key="i" class="clone-warning-line">
            <el-icon><WarningFilled /></el-icon><span>{{ w }}</span>
          </div>
        </div>

        <div class="field-block">
          <div class="ref-head">
            <label class="field-label">参考音频对应的文字</label>
            <span class="ref-badge" :class="{ 'is-empty': !refText.trim() }">
              {{ refText.trim() ? '已识别，可修改' : '尚未填写' }}
            </span>
          </div>
          <el-input
            v-model="refText"
            type="textarea"
            :rows="3"
            resize="none"
            maxlength="2000"
            show-word-limit
            placeholder="请输入这段参考音频中实际说出的文字；真实模型（CosyVoice 3）零样本克隆必须提供准确的参考文本。"
            data-testid="clone-ref-text"
          />
          <div class="field-hint">
            请核对识别结果是否与音频一致。使用真实模型生成前必须填写准确文本；Mock 测试音模式不依赖该文本。
          </div>
        </div>

        <div class="privacy-note">
          <el-icon><CircleCheckFilled /></el-icon>
          <span>
            {{ createdVoice.delete_original_after_generation ? '原始上传文件已删除，仅保留处理后的参考片段。' : '已按你的选择保留原始上传文件。' }}
            参考文本确认后，可在右侧音色列表中点击该音色，为当前片段配音。
          </span>
        </div>

        <div v-if="localError" class="dialog-error" role="alert" data-testid="clone-error">
          <el-icon><WarningFilled /></el-icon><span>{{ localError }}</span>
        </div>
      </template>
    </div>

    <template #footer>
      <div v-if="beforeUpload" class="dialog-footer">
        <el-button :disabled="submitting" @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="clone-submit" @click="submitUpload">
          上传并创建音色
        </el-button>
      </div>
      <div v-else class="dialog-footer">
        <el-button type="primary" :loading="savingText" data-testid="clone-save" @click="saveAndFinish">
          <el-icon v-if="!savingText" style="margin-right: 5px"><Finished /></el-icon>确认并完成
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.clone-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.step-strip {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 2px 0 2px;
}
.step-item {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--muted);
  white-space: nowrap;
}
.step-num {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-mono);
  font-size: 10.5px;
  border: 1px solid var(--line-strong);
  background: rgba(255, 255, 255, 0.04);
}
.step-item.is-active {
  color: var(--accent-strong);
}
.step-item.is-active .step-num {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--accent-ink);
}
.step-item.is-done {
  color: var(--teal);
}
.step-item.is-done .step-num {
  border-color: rgba(89, 214, 195, 0.5);
  color: var(--teal);
  background: rgba(89, 214, 195, 0.1);
}
.step-line {
  flex: 1;
  height: 1px;
  background: var(--line-strong);
}
.step-line.is-done {
  background: rgba(89, 214, 195, 0.5);
}
.field-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field-label {
  font-size: 12.5px;
  font-weight: 650;
  color: var(--text);
  letter-spacing: 0.01em;
}
.field-hint {
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--muted);
}
.file-input {
  display: none;
}
.dropzone {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 5px;
  text-align: center;
  padding: 24px 18px;
  border-radius: 14px;
  border: 1px dashed rgba(255, 255, 255, 0.22);
  background: rgba(255, 255, 255, 0.022);
  cursor: pointer;
  transition: border-color 0.2s ease, background 0.2s ease, transform 0.2s ease;
}
.dropzone:hover,
.dropzone.is-dragging {
  border-color: rgba(245, 180, 92, 0.65);
  background: rgba(245, 180, 92, 0.07);
}
.dropzone.is-dragging {
  transform: scale(1.005);
}
.drop-icon {
  width: 46px;
  height: 46px;
  border-radius: 14px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--accent);
  background: rgba(245, 180, 92, 0.1);
  border: 1px solid rgba(245, 180, 92, 0.2);
}
.drop-title {
  margin-top: 3px;
  font-size: 13.5px;
  font-weight: 650;
  color: var(--text);
}
.drop-desc {
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.6;
  max-width: 420px;
}
.file-chip {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px solid rgba(89, 214, 195, 0.26);
  background: rgba(89, 214, 195, 0.06);
}
.file-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--teal);
  background: rgba(89, 214, 195, 0.12);
  flex-shrink: 0;
}
.file-info {
  flex: 1;
  min-width: 0;
}
.file-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.file-meta {
  font-size: 11.5px;
  color: var(--muted);
}
.consent-warning {
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.6;
  padding-left: 25px;
}
.upload-progress {
  padding: 10px 12px;
  border-radius: 11px;
  background: rgba(108, 198, 255, 0.07);
  border: 1px solid rgba(108, 198, 255, 0.2);
}
.upload-progress-head {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: #b9def7;
  margin-bottom: 6px;
}
.upload-bar {
  height: 5px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.1);
  overflow: hidden;
}
.upload-bar-fill {
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #4c9ee8, var(--sky), var(--accent));
  transition: width 0.2s ease;
}
.dialog-error {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  padding: 9px 11px;
  border-radius: 10px;
  background: rgba(255, 120, 120, 0.1);
  border: 1px solid rgba(255, 120, 120, 0.24);
  color: #ffb4b4;
  font-size: 12.5px;
  line-height: 1.6;
}
.dialog-error .el-icon {
  margin-top: 2px;
  flex-shrink: 0;
}
.created-card {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 11px 12px;
  border-radius: 14px;
  border: 1px solid rgba(181, 156, 255, 0.28);
  background: linear-gradient(140deg, rgba(181, 156, 255, 0.12), rgba(181, 156, 255, 0.035));
}
.created-avatar {
  width: 42px;
  height: 42px;
  border-radius: 12px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-display);
  font-size: 19px;
  font-weight: 700;
  color: #d9ceff;
  background: rgba(181, 156, 255, 0.18);
  border: 1px solid rgba(181, 156, 255, 0.3);
  flex-shrink: 0;
}
.created-info {
  flex: 1;
  min-width: 0;
}
.created-name {
  font-size: 14px;
  font-weight: 680;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.voice-kind {
  margin-left: 5px;
  padding: 1px 6px;
  border-radius: 5px;
  font-size: 10px;
  font-weight: 650;
  color: #cfc1ff;
  background: rgba(181, 156, 255, 0.16);
  vertical-align: 1px;
}
.created-meta {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--muted);
}
.clone-warnings {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 9px 11px;
  border-radius: 10px;
  background: rgba(245, 180, 92, 0.08);
  border: 1px solid rgba(245, 180, 92, 0.2);
}
.clone-warning-line {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 12px;
  line-height: 1.6;
  color: #f0d0a1;
}
.clone-warning-line .el-icon {
  margin-top: 3px;
  flex-shrink: 0;
}
.ref-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.ref-badge {
  font-size: 11px;
  font-weight: 600;
  color: var(--teal);
}
.ref-badge.is-empty {
  color: var(--accent-strong);
}
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
