<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  CircleCheckFilled,
  Delete,
  InfoFilled,
  Lock,
  Microphone,
  Plus,
  RefreshRight,
  UserFilled,
  WarningFilled,
} from '@element-plus/icons-vue'
import { api, errorMessage } from '@/api/client'
import type { Voice } from '@/types'
import VoiceCard from '@/components/VoiceCard.vue'
import VoiceCloneDialog from '@/components/VoiceCloneDialog.vue'
import { useVoicePreview } from '@/composables/useVoicePreview'

const { stop: stopPreview } = useVoicePreview()

const voices = ref<Voice[]>([])
const loading = ref(true)
const loadError = ref<string | null>(null)
const cloneVisible = ref(false)
const deletingId = ref<string | null>(null)

const presetVoices = computed(() => voices.value.filter((v) => v.type === 'preset'))
const clonedVoices = computed(() => voices.value.filter((v) => v.type === 'cloned'))

const editVisible = ref(false)
const editTarget = ref<Voice | null>(null)
const editForm = reactive({ name: '', description: '', reference_text: '' })
const editError = ref<string | null>(null)
const editSubmitting = ref(false)

async function loadVoices() {
  loading.value = true
  loadError.value = null
  try {
    voices.value = await api.listVoices()
  } catch (err) {
    loadError.value = errorMessage(err, '加载音色列表失败')
  } finally {
    loading.value = false
  }
}

function openClone() {
  cloneVisible.value = true
}

function onCloned(voice: Voice) {
  const idx = voices.value.findIndex((v) => v.id === voice.id)
  if (idx >= 0) voices.value[idx] = voice
  else voices.value = [...voices.value, voice]
  void loadVoices()
}

function openEdit(voice: Voice) {
  stopPreview()
  editTarget.value = voice
  editForm.name = voice.name
  editForm.description = voice.description ?? ''
  editForm.reference_text = voice.reference_text ?? ''
  editError.value = null
  editSubmitting.value = false
  editVisible.value = true
}

async function submitEdit() {
  if (editSubmitting.value || !editTarget.value) return
  const name = editForm.name.trim()
  if (!name) {
    editError.value = '请填写音色名称'
    return
  }
  if (name.length > 40) {
    editError.value = '音色名称不能超过 40 个字符'
    return
  }
  editSubmitting.value = true
  editError.value = null
  try {
    const updated = await api.updateVoice(editTarget.value.id, {
      name,
      description: editForm.description.trim(),
      reference_text: editForm.reference_text.trim(),
    })
    const idx = voices.value.findIndex((v) => v.id === updated.id)
    if (idx >= 0) voices.value[idx] = updated
    editVisible.value = false
    ElMessage.success('音色信息已更新')
  } catch (err) {
    editError.value = errorMessage(err, '更新音色失败')
  } finally {
    editSubmitting.value = false
  }
}

async function confirmDelete(voice: Voice) {
  if (deletingId.value) return
  const inUse = voice.id
  try {
    await ElMessageBox.confirm(
      `删除自定义音色「${voice.name}」后，会同时清理它的参考音频、特征缓存与临时文件，且无法恢复。如果仍有项目片段绑定该音色，需要先改绑其他音色。`,
      '删除音色',
      {
        type: 'warning',
        confirmButtonText: '确认删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
      },
    )
  } catch {
    return
  }
  deletingId.value = voice.id
  if (inUse) stopPreview()
  try {
    await api.deleteVoice(voice.id)
    voices.value = voices.value.filter((v) => v.id !== voice.id)
    ElMessage.success(`音色「${voice.name}」已删除，相关参考文件已清理`)
  } catch (err) {
    ElMessage.error(errorMessage(err, '删除音色失败'))
  } finally {
    deletingId.value = null
  }
}

onMounted(() => {
  void loadVoices()
})

onBeforeUnmount(() => {
  stopPreview()
})
</script>

<template>
  <div class="voices-view" data-testid="voices-view">
    <section class="vv-hero">
      <div class="vv-hero-copy">
        <span class="eyebrow">VOICE LIBRARY · 音色库</span>
        <h1 class="vv-title">预设音色与自定义克隆</h1>
        <p class="vv-lead">
          预设音色开箱即用；自定义音色只需上传 8～15 秒清晰人声，系统会完成降噪、切片、响度标准化与参考文本识别，供零样本语音克隆复用。
        </p>
      </div>
      <div class="vv-hero-actions">
        <el-button type="primary" size="large" :icon="Microphone" data-testid="voices-clone-btn" @click="openClone">
          克隆新音色
        </el-button>
        <button class="btn-ghost" type="button" :disabled="loading" data-testid="voices-refresh" @click="loadVoices">
          <el-icon :class="{ spin: loading }"><RefreshRight /></el-icon>
          刷新
        </button>
      </div>
    </section>

    <div class="vv-notices">
      <div class="vv-note">
        <el-icon><Lock /></el-icon>
        <div>
          <strong>本地保存，不上传云端</strong>
          <p>
            自定义音色保存的是参考音频、参考文本与提取出的声学特征，不会为每个音色训练一个独立模型。默认不会把参考音频上传到任何第三方服务；若后续接入云端
            TTS，会在任务开始前明确告知并征得同意。
          </p>
        </div>
      </div>
      <div class="vv-note is-warning">
        <el-icon><WarningFilled /></el-icon>
        <div>
          <strong>授权与使用边界</strong>
          <p>
            创建克隆音色前必须确认你拥有该声音的合法授权或已获得本人明确同意。生成内容仅可在授权范围内使用，不得用于冒充他人、伪造身份、诈骗或误导公众，并请遵守所在平台的规则与法律法规。
          </p>
        </div>
      </div>
    </div>

    <div v-if="loading" class="vv-loading" aria-busy="true" data-testid="voices-loading">
      <div v-for="n in 4" :key="n" class="panel vv-skeleton">
        <div class="vv-sk-avatar" />
        <div class="vv-sk-lines">
          <div class="vv-sk-line is-title" />
          <div class="vv-sk-line" />
        </div>
      </div>
    </div>

    <div v-else-if="loadError" class="panel vv-error" role="alert" data-testid="voices-error">
      <el-icon class="vv-error-icon"><WarningFilled /></el-icon>
      <h3>无法加载音色列表</h3>
      <p>{{ loadError }}</p>
      <button class="btn-ghost is-accent" type="button" @click="loadVoices">
        <el-icon><RefreshRight /></el-icon>
        重试
      </button>
    </div>

    <template v-else>
      <section class="vv-section" data-testid="voices-preset-section">
        <header class="vv-section-head">
          <h2 class="vv-section-title">
            <el-icon><UserFilled /></el-icon>
            预设音色
            <span class="vv-count mono">{{ presetVoices.length }}</span>
          </h2>
          <p class="section-hint">项目自带的示例音色，可点击卡片直接试听参考音频。</p>
        </header>
        <div v-if="presetVoices.length" class="vv-grid">
          <VoiceCard v-for="voice in presetVoices" :key="voice.id" :voice="voice" show-manage />
        </div>
        <div v-else class="panel vv-empty">
          <div class="empty-state">
            <span class="empty-icon"><el-icon><UserFilled /></el-icon></span>
            <h3 class="empty-title">暂未检测到预设音色</h3>
            <p class="empty-desc">后端启动时会自动初始化预设音色。若持续为空，请检查后端日志或重新启动服务。</p>
          </div>
        </div>
      </section>

      <section class="vv-section" data-testid="voices-cloned-section">
        <header class="vv-section-head">
          <h2 class="vv-section-title">
            <el-icon><Microphone /></el-icon>
            自定义音色
            <span class="vv-count mono">{{ clonedVoices.length }}</span>
          </h2>
          <p class="section-hint">通过参考音频克隆，可复用、重命名、试听与删除。</p>
        </header>
        <div v-if="clonedVoices.length" class="vv-grid">
          <VoiceCard
            v-for="voice in clonedVoices"
            :key="voice.id"
            :voice="voice"
            show-manage
            @edit="openEdit"
            @delete="confirmDelete"
          />
        </div>
        <div v-else class="panel vv-empty" data-testid="voices-cloned-empty">
          <div class="empty-state">
            <span class="empty-icon"><el-icon><Microphone /></el-icon></span>
            <h3 class="empty-title">还没有自定义音色</h3>
            <p class="empty-desc">
              上传一段 8～15 秒的清晰人声（支持 MP3 / WAV / M4A，5～60 秒，单文件不超过 30 MB），并勾选授权确认，即可创建自己的音色。
            </p>
            <div class="vv-empty-actions">
              <el-button type="primary" :icon="Plus" data-testid="voices-empty-clone" @click="openClone">克隆第一个音色</el-button>
            </div>
          </div>
        </div>
      </section>

      <section class="vv-tips panel">
        <div class="vv-tip">
          <el-icon><InfoFilled /></el-icon>
          <div>
            <strong>怎样获得更稳定的克隆效果？</strong>
            <p>参考音频选择安静环境下、无背景音乐、只有一位说话人的干声；上传后请务必核对并修正识别出的参考文本，使其与音频内容逐字一致。</p>
          </div>
        </div>
        <div class="vv-tip">
          <el-icon><CircleCheckFilled /></el-icon>
          <div>
            <strong>原始上传文件的处理</strong>
            <p>克隆时可选择“生成后删除原始上传文件”（默认开启）。系统只保留预处理后的参考音频与参考文本；删除音色时会一并清理这些文件及缓存。</p>
          </div>
        </div>
      </section>
    </template>

    <VoiceCloneDialog v-model="cloneVisible" @created="onCloned" />

    <el-dialog v-model="editVisible" title="编辑自定义音色" width="520px" :close-on-click-modal="false" append-to-body>
      <form class="vv-form" @submit.prevent="submitEdit">
        <label class="vv-field">
          <span class="vv-field-label">音色名称</span>
          <el-input v-model="editForm.name" maxlength="40" show-word-limit data-testid="voice-edit-name" />
        </label>
        <label class="vv-field">
          <span class="vv-field-label">简介</span>
          <el-input
            v-model="editForm.description"
            type="textarea"
            :rows="2"
            maxlength="200"
            show-word-limit
            placeholder="描述音色特点与适用场景"
            data-testid="voice-edit-desc"
          />
        </label>
        <label class="vv-field">
          <span class="vv-field-label">参考文本</span>
          <el-input
            v-model="editForm.reference_text"
            type="textarea"
            :rows="3"
            maxlength="1000"
            placeholder="参考音频中实际说出的文字，需与音频逐字一致"
            data-testid="voice-edit-reftext"
          />
          <span class="section-hint">真实模型（如 CosyVoice 3）要求参考文本与参考音频内容一致，修改后下次生成生效。</span>
        </label>
        <p v-if="editError" class="vv-form-error" role="alert" data-testid="voice-edit-error">{{ editError }}</p>
        <div class="vv-form-actions">
          <el-button @click="editVisible = false">取消</el-button>
          <el-button type="primary" native-type="submit" :loading="editSubmitting" data-testid="voice-edit-submit">
            保存修改
          </el-button>
        </div>
      </form>
    </el-dialog>
  </div>
</template>

<style scoped>
.voices-view {
  display: flex;
  flex-direction: column;
  gap: 22px;
  animation: rise-in 0.35s ease both;
}

.vv-hero {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  padding: 32px 34px 28px;
  border-radius: 26px;
  border: 1px solid var(--line);
  background:
    radial-gradient(520px 260px at 90% 0%, rgba(181, 156, 255, 0.14), transparent 70%),
    radial-gradient(420px 240px at 0% 100%, rgba(245, 180, 92, 0.1), transparent 70%),
    linear-gradient(180deg, rgba(24, 32, 49, 0.92), rgba(14, 19, 30, 0.96));
  box-shadow: var(--shadow-panel);
}
.vv-hero-copy {
  max-width: 660px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.vv-title {
  margin: 0;
  font-family: var(--font-display);
  font-size: clamp(23px, 3vw, 34px);
  font-weight: 700;
  letter-spacing: 0.015em;
  line-height: 1.3;
}
.vv-lead {
  margin: 0;
  color: var(--text-2);
  font-size: 14px;
  line-height: 1.75;
}
.vv-hero-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
  flex-shrink: 0;
  min-width: 168px;
}
.vv-hero-actions .btn-ghost {
  height: 38px;
}

.vv-notices {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.vv-note {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 14px 16px;
  border-radius: 16px;
  border: 1px solid rgba(181, 156, 255, 0.2);
  background: rgba(181, 156, 255, 0.07);
  color: #cdc5e8;
  font-size: 12.5px;
  line-height: 1.65;
}
.vv-note > .el-icon {
  flex-shrink: 0;
  margin-top: 3px;
  font-size: 15px;
  color: var(--violet);
}
.vv-note strong {
  display: block;
  color: #e2dcf7;
  font-size: 13px;
  margin-bottom: 2px;
}
.vv-note p {
  margin: 0;
}
.vv-note.is-warning {
  border-color: rgba(245, 180, 92, 0.22);
  background: rgba(245, 180, 92, 0.07);
  color: #e9d3b1;
}
.vv-note.is-warning > .el-icon {
  color: var(--accent);
}
.vv-note.is-warning strong {
  color: #f6dfbf;
}

.vv-section {
  display: flex;
  flex-direction: column;
  gap: 13px;
}
.vv-section-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}
.vv-section-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: 16px;
  font-weight: 680;
  color: var(--text);
}
.vv-section-title .el-icon {
  color: var(--accent);
  font-size: 16px;
}
.vv-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  height: 20px;
  padding: 0 7px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid var(--line);
  color: var(--text-2);
  font-size: 11px;
  font-weight: 600;
}

.vv-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 14px;
}

.vv-empty {
  padding: 6px;
}
.vv-empty-actions {
  display: flex;
  justify-content: center;
  margin-top: 10px;
}

.vv-loading {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 14px;
}
.vv-skeleton {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 18px;
}
.vv-sk-avatar {
  width: 52px;
  height: 52px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.06);
  flex-shrink: 0;
}
.vv-sk-lines {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.vv-sk-line {
  height: 11px;
  border-radius: 6px;
  background: linear-gradient(90deg, rgba(255, 255, 255, 0.05), rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0.05));
  background-size: 200% 100%;
  animation: vv-shimmer 1.4s ease infinite;
}
.vv-sk-line.is-title {
  width: 44%;
  height: 15px;
}
@keyframes vv-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

.vv-error {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 38px 24px;
  text-align: center;
}
.vv-error-icon {
  font-size: 30px;
  color: var(--danger);
}
.vv-error h3 {
  margin: 4px 0 0;
  font-size: 15.5px;
  color: var(--text);
}
.vv-error p {
  margin: 0 0 10px;
  color: var(--muted);
  font-size: 13px;
  max-width: 460px;
}

.vv-tips {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
  padding: 20px 22px;
}
.vv-tip {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--text-2);
}
.vv-tip > .el-icon {
  flex-shrink: 0;
  margin-top: 3px;
  color: var(--accent);
  font-size: 15px;
}
.vv-tip strong {
  display: block;
  color: var(--text);
  font-size: 13px;
  margin-bottom: 2px;
}
.vv-tip p {
  margin: 0;
  color: var(--muted);
}

.vv-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.vv-field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.vv-field-label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-2);
  letter-spacing: 0.02em;
}
.vv-form-error {
  margin: 0;
  padding: 9px 12px;
  border-radius: 10px;
  border: 1px solid rgba(255, 120, 120, 0.3);
  background: rgba(255, 120, 120, 0.1);
  color: #ffb3b3;
  font-size: 12.5px;
  line-height: 1.55;
}
.vv-form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 2px;
}

@media (max-width: 900px) {
  .vv-hero {
    flex-direction: column;
    align-items: stretch;
    padding: 24px 22px;
  }
  .vv-hero-actions {
    flex-direction: row;
  }
  .vv-hero-actions > * {
    flex: 1;
  }
  .vv-notices,
  .vv-tips {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 640px) {
  .vv-grid {
    grid-template-columns: 1fr;
  }
}
</style>
