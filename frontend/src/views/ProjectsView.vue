<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Clock,
  Delete,
  Document,
  EditPen,
  FolderOpened,
  Loading,
  Plus,
  RefreshRight,
  Right,
  WarningFilled,
} from '@element-plus/icons-vue'
import { api, errorMessage } from '@/api/client'
import type { Project } from '@/types'
import { formatDateTime, formatTime } from '@/utils/time'

const router = useRouter()

const projects = ref<Project[]>([])
const loading = ref(true)
const loadError = ref<string | null>(null)
const creating = ref(false)

const createVisible = ref(false)
const createForm = reactive({ name: '', description: '' })
const createError = ref<string | null>(null)
const createSubmitting = ref(false)

const renameVisible = ref(false)
const renameTarget = ref<Project | null>(null)
const renameForm = reactive({ name: '', description: '' })
const renameError = ref<string | null>(null)
const renameSubmitting = ref(false)

const deletingId = ref<string | null>(null)

const totalSegments = computed(() => projects.value.reduce((sum, p) => sum + (p.segment_count ?? 0), 0))
const readySegments = computed(() => projects.value.reduce((sum, p) => sum + (p.ready_count ?? 0), 0))

async function loadProjects() {
  loading.value = true
  loadError.value = null
  try {
    projects.value = await api.listProjects()
  } catch (err) {
    loadError.value = errorMessage(err, '加载项目列表失败')
  } finally {
    loading.value = false
  }
}

function openCreate() {
  createForm.name = ''
  createForm.description = ''
  createError.value = null
  createSubmitting.value = false
  createVisible.value = true
}

async function submitCreate() {
  if (createSubmitting.value) return
  const name = createForm.name.trim()
  if (!name) {
    createError.value = '请填写项目名称'
    return
  }
  if (name.length > 60) {
    createError.value = '项目名称不能超过 60 个字符'
    return
  }
  createSubmitting.value = true
  createError.value = null
  try {
    const created = await api.createProject({ name, description: createForm.description.trim() })
    createVisible.value = false
    ElMessage.success(`项目「${created.name}」已创建`)
    await router.push({ name: 'workspace', params: { id: created.id } })
  } catch (err) {
    createError.value = errorMessage(err, '创建项目失败')
  } finally {
    createSubmitting.value = false
  }
}

function openRename(project: Project) {
  renameTarget.value = project
  renameForm.name = project.name
  renameForm.description = project.description ?? ''
  renameError.value = null
  renameSubmitting.value = false
  renameVisible.value = true
}

async function submitRename() {
  if (renameSubmitting.value || !renameTarget.value) return
  const name = renameForm.name.trim()
  if (!name) {
    renameError.value = '请填写项目名称'
    return
  }
  if (name.length > 60) {
    renameError.value = '项目名称不能超过 60 个字符'
    return
  }
  renameSubmitting.value = true
  renameError.value = null
  try {
    const updated = await api.updateProject(renameTarget.value.id, {
      name,
      description: renameForm.description.trim(),
    })
    const idx = projects.value.findIndex((p) => p.id === updated.id)
    if (idx >= 0) projects.value[idx] = { ...projects.value[idx], ...updated }
    renameVisible.value = false
    ElMessage.success('项目信息已更新')
  } catch (err) {
    renameError.value = errorMessage(err, '更新项目失败')
  } finally {
    renameSubmitting.value = false
  }
}

async function confirmDelete(project: Project) {
  if (deletingId.value) return
  try {
    await ElMessageBox.confirm(
      `删除项目「${project.name}」后，其对话片段、生成音频与导出文件都会被清除，且无法恢复。`,
      '删除项目',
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
  deletingId.value = project.id
  try {
    await api.deleteProject(project.id)
    projects.value = projects.value.filter((p) => p.id !== project.id)
    ElMessage.success('项目已删除')
  } catch (err) {
    ElMessage.error(errorMessage(err, '删除项目失败'))
  } finally {
    deletingId.value = null
  }
}

function openProject(project: Project) {
  void router.push({ name: 'workspace', params: { id: project.id } })
}

function progressPercent(project: Project): number {
  if (!project.segment_count) return 0
  return Math.round(((project.ready_count ?? 0) / project.segment_count) * 100)
}

onMounted(() => {
  void loadProjects()
})
</script>

<template>
  <div class="projects-view" data-testid="projects-view">
    <section class="pv-hero">
      <div class="pv-hero-copy">
        <span class="eyebrow">PROJECTS · 项目</span>
        <h1 class="pv-title">把一段对话，变成一场声音演出</h1>
        <p class="pv-lead">
          导入按行书写的角色对话，为每个角色绑定不同音色，按时间轴逐段生成并合成完整音频。所有处理都在本地完成，音频不会上传到第三方云端。
        </p>
        <div class="pv-stats">
          <div class="pv-stat">
            <span class="pv-stat-value mono">{{ projects.length }}</span>
            <span class="pv-stat-label">项目</span>
          </div>
          <div class="pv-stat">
            <span class="pv-stat-value mono">{{ totalSegments }}</span>
            <span class="pv-stat-label">对话片段</span>
          </div>
          <div class="pv-stat">
            <span class="pv-stat-value mono">{{ readySegments }}</span>
            <span class="pv-stat-label">已生成片段</span>
          </div>
        </div>
      </div>
      <div class="pv-hero-actions">
        <el-button type="primary" size="large" :icon="Plus" data-testid="project-create-btn" @click="openCreate">
          新建项目
        </el-button>
        <router-link class="btn-ghost" to="/voices">
          <el-icon><Document /></el-icon>
          管理音色库
        </router-link>
      </div>
    </section>

    <div class="pv-toolbar">
      <h2 class="pv-section-title">我的项目</h2>
      <button class="btn-ghost btn-small" type="button" :disabled="loading" data-testid="project-refresh" @click="loadProjects">
        <el-icon :class="{ spin: loading }"><RefreshRight /></el-icon>
        刷新
      </button>
    </div>

    <div v-if="loading" class="pv-grid" aria-busy="true" data-testid="projects-loading">
      <div v-for="n in 3" :key="n" class="panel pv-card is-skeleton">
        <div class="sk-line sk-title" />
        <div class="sk-line" />
        <div class="sk-line is-short" />
        <div class="sk-foot" />
      </div>
    </div>

    <div v-else-if="loadError" class="panel pv-error" role="alert" data-testid="projects-error">
      <el-icon class="pv-error-icon"><WarningFilled /></el-icon>
      <h3>无法加载项目列表</h3>
      <p>{{ loadError }}</p>
      <button class="btn-ghost is-accent" type="button" @click="loadProjects">
        <el-icon><RefreshRight /></el-icon>
        重试
      </button>
    </div>

    <div v-else-if="!projects.length" class="panel pv-empty" data-testid="projects-empty">
      <div class="empty-state">
        <span class="empty-icon"><el-icon><FolderOpened /></el-icon></span>
        <h3 class="empty-title">还没有项目</h3>
        <p class="empty-desc">
          新建一个项目，导入对话文本并选择音色，就可以开始生成第一段配音。首次使用建议先看看音色库里的 4 种预设音色。
        </p>
        <div class="pv-empty-actions">
          <el-button type="primary" :icon="Plus" data-testid="project-empty-create" @click="openCreate">新建第一个项目</el-button>
          <router-link class="btn-ghost" to="/voices">浏览音色库</router-link>
        </div>
      </div>
    </div>

    <div v-else class="pv-grid" data-testid="projects-grid">
      <article
        v-for="(project, index) in projects"
        :key="project.id"
        class="panel pv-card"
        :data-testid="`project-card-${index}`"
        :data-project-id="project.id"
        tabindex="0"
        role="link"
        @click="openProject(project)"
        @keydown.enter.prevent="openProject(project)"
      >
        <header class="pv-card-head">
          <div class="pv-card-title-wrap">
            <h3 class="pv-card-title">{{ project.name }}</h3>
            <p class="pv-card-desc">{{ project.description || '暂无项目说明' }}</p>
          </div>
          <div class="pv-card-actions">
            <button
              class="icon-btn"
              type="button"
              title="编辑名称与说明"
              aria-label="编辑项目"
              :data-testid="`project-rename-${index}`"
              @click.stop="openRename(project)"
            >
              <el-icon><EditPen /></el-icon>
            </button>
            <button
              class="icon-btn is-danger"
              type="button"
              title="删除项目"
              aria-label="删除项目"
              :disabled="deletingId === project.id"
              :data-testid="`project-delete-${index}`"
              @click.stop="confirmDelete(project)"
            >
              <el-icon v-if="deletingId === project.id" class="spin"><Loading /></el-icon>
              <el-icon v-else><Delete /></el-icon>
            </button>
          </div>
        </header>

        <div class="pv-card-meta">
          <span class="chip">
            <el-icon><Clock /></el-icon>
            <span class="mono">{{ formatTime(project.total_duration) }}</span>
          </span>
          <span class="chip">
            <el-icon><Document /></el-icon>
            {{ project.segment_count ?? 0 }} 段台词
          </span>
          <span class="chip" :class="{ 'chip-ok': project.ready_count > 0 && project.ready_count >= project.segment_count }">
            已生成 {{ project.ready_count ?? 0 }} / {{ project.segment_count ?? 0 }}
          </span>
        </div>

        <div class="pv-progress" aria-hidden="true">
          <div class="pv-progress-bar" :style="{ width: `${progressPercent(project)}%` }" />
        </div>

        <footer class="pv-card-foot">
          <span class="muted pv-updated">更新于 {{ formatDateTime(project.updated_at) }}</span>
          <span class="pv-open">
            进入工作台
            <el-icon><Right /></el-icon>
          </span>
        </footer>
      </article>
    </div>

    <el-dialog v-model="createVisible" title="新建项目" width="460px" :close-on-click-modal="false" append-to-body>
      <form class="pv-form" @submit.prevent="submitCreate">
        <label class="pv-field">
          <span class="pv-field-label">项目名称</span>
          <el-input
            v-model="createForm.name"
            maxlength="60"
            show-word-limit
            placeholder="例如：雨夜书店有声短剧"
            data-testid="project-name-input"
            autofocus
          />
        </label>
        <label class="pv-field">
          <span class="pv-field-label">项目说明（可选）</span>
          <el-input
            v-model="createForm.description"
            type="textarea"
            :rows="3"
            maxlength="200"
            show-word-limit
            placeholder="记录用途、风格或台词背景"
            data-testid="project-desc-input"
          />
        </label>
        <p v-if="createError" class="pv-form-error" role="alert" data-testid="project-create-error">{{ createError }}</p>
        <div class="pv-form-actions">
          <el-button @click="createVisible = false">取消</el-button>
          <el-button type="primary" native-type="submit" :loading="createSubmitting" data-testid="project-create-submit">
            创建并进入
          </el-button>
        </div>
      </form>
    </el-dialog>

    <el-dialog v-model="renameVisible" title="编辑项目" width="460px" :close-on-click-modal="false" append-to-body>
      <form class="pv-form" @submit.prevent="submitRename">
        <label class="pv-field">
          <span class="pv-field-label">项目名称</span>
          <el-input v-model="renameForm.name" maxlength="60" show-word-limit data-testid="project-rename-input" />
        </label>
        <label class="pv-field">
          <span class="pv-field-label">项目说明（可选）</span>
          <el-input v-model="renameForm.description" type="textarea" :rows="3" maxlength="200" show-word-limit />
        </label>
        <p v-if="renameError" class="pv-form-error" role="alert">{{ renameError }}</p>
        <div class="pv-form-actions">
          <el-button @click="renameVisible = false">取消</el-button>
          <el-button type="primary" native-type="submit" :loading="renameSubmitting" data-testid="project-rename-submit">
            保存
          </el-button>
        </div>
      </form>
    </el-dialog>
  </div>
</template>

<style scoped>
.projects-view {
  display: flex;
  flex-direction: column;
  gap: 22px;
  animation: rise-in 0.35s ease both;
}

.pv-hero {
  position: relative;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 28px;
  padding: 34px 36px 30px;
  border-radius: 26px;
  border: 1px solid var(--line);
  background:
    radial-gradient(520px 260px at 92% 0%, rgba(245, 180, 92, 0.14), transparent 70%),
    radial-gradient(420px 240px at 0% 100%, rgba(89, 214, 195, 0.09), transparent 70%),
    linear-gradient(180deg, rgba(24, 32, 49, 0.92), rgba(14, 19, 30, 0.96));
  box-shadow: var(--shadow-panel);
  overflow: hidden;
}
.pv-hero-copy {
  max-width: 660px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.pv-title {
  margin: 0;
  font-family: var(--font-display);
  font-size: clamp(24px, 3.1vw, 36px);
  font-weight: 700;
  letter-spacing: 0.015em;
  line-height: 1.28;
  color: var(--text);
}
.pv-lead {
  margin: 0;
  color: var(--text-2);
  font-size: 14px;
  line-height: 1.75;
  max-width: 600px;
}
.pv-stats {
  display: flex;
  gap: 28px;
  margin-top: 8px;
}
.pv-stat {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.pv-stat-value {
  font-size: 22px;
  font-weight: 700;
  color: var(--accent-strong);
  line-height: 1.2;
}
.pv-stat-label {
  font-size: 11.5px;
  color: var(--muted);
  letter-spacing: 0.06em;
}
.pv-hero-actions {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 10px;
  flex-shrink: 0;
  min-width: 168px;
}
.pv-hero-actions .btn-ghost {
  height: 38px;
}

.pv-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 4px;
}
.pv-section-title {
  margin: 0;
  font-size: 16px;
  font-weight: 680;
  color: var(--text);
  letter-spacing: 0.01em;
}

.pv-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 18px;
}

.pv-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 20px 20px 16px;
  cursor: pointer;
  transition: transform 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
  outline: none;
}
.pv-card:not(.is-skeleton):hover,
.pv-card:not(.is-skeleton):focus-visible {
  transform: translateY(-3px);
  border-color: rgba(245, 180, 92, 0.32);
  box-shadow: 0 26px 60px rgba(0, 0, 0, 0.36), 0 0 0 1px rgba(245, 180, 92, 0.08);
}
.pv-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}
.pv-card-title-wrap {
  min-width: 0;
}
.pv-card-title {
  margin: 0;
  font-size: 17px;
  font-weight: 680;
  color: var(--text);
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pv-card-desc {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: var(--muted);
  line-height: 1.6;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  min-height: 40px;
}
.pv-card-actions {
  display: flex;
  gap: 2px;
  flex-shrink: 0;
  margin: -4px -6px 0 0;
}
.pv-card-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.pv-card-meta .chip .el-icon {
  font-size: 11px;
}
.pv-progress {
  height: 5px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.07);
  overflow: hidden;
}
.pv-progress-bar {
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--teal), var(--accent));
  transition: width 0.4s ease;
}
.pv-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 4px;
  border-top: 1px solid var(--line);
  margin-top: 2px;
  padding-top: 12px;
}
.pv-updated {
  font-size: 11.5px;
}
.pv-open {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--accent);
  transition: gap 0.2s ease;
}
.pv-card:hover .pv-open {
  gap: 8px;
}

.pv-card.is-skeleton {
  cursor: default;
  pointer-events: none;
}
.sk-line {
  height: 12px;
  border-radius: 6px;
  background: linear-gradient(90deg, rgba(255, 255, 255, 0.05), rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0.05));
  background-size: 200% 100%;
  animation: sk-shimmer 1.4s ease infinite;
}
.sk-title {
  height: 18px;
  width: 55%;
}
.sk-line.is-short {
  width: 36%;
}
.sk-foot {
  height: 30px;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.04);
  margin-top: 8px;
}
@keyframes sk-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

.pv-empty {
  padding: 10px;
}
.pv-empty-actions {
  display: flex;
  gap: 10px;
  margin-top: 12px;
  flex-wrap: wrap;
  justify-content: center;
}

.pv-error {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 38px 24px;
  text-align: center;
}
.pv-error-icon {
  font-size: 30px;
  color: var(--danger);
}
.pv-error h3 {
  margin: 4px 0 0;
  font-size: 15.5px;
  color: var(--text);
}
.pv-error p {
  margin: 0 0 10px;
  color: var(--muted);
  font-size: 13px;
  max-width: 460px;
}

.pv-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.pv-field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.pv-field-label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-2);
  letter-spacing: 0.02em;
}
.pv-form-error {
  margin: 0;
  padding: 9px 12px;
  border-radius: 10px;
  border: 1px solid rgba(255, 120, 120, 0.3);
  background: rgba(255, 120, 120, 0.1);
  color: #ffb3b3;
  font-size: 12.5px;
  line-height: 1.55;
}
.pv-form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 2px;
}

@media (max-width: 900px) {
  .pv-hero {
    flex-direction: column;
    align-items: stretch;
    padding: 24px 22px;
  }
  .pv-hero-actions {
    flex-direction: row;
  }
  .pv-hero-actions > * {
    flex: 1;
  }
}
@media (max-width: 640px) {
  .pv-stats {
    gap: 18px;
  }
  .pv-grid {
    grid-template-columns: 1fr;
  }
}
</style>
