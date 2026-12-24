<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { UserFilled, WarningFilled } from '@element-plus/icons-vue'
import { errorMessage } from '@/api/client'
import { useProjectStore } from '@/stores/project'
import { toneClass } from '@/utils/colors'

const props = defineProps<{
  modelValue: boolean
  roles: Array<{ name: string; count: number }>
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
}>()

const store = useProjectStore()
const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})
const mapping = ref<Record<string, string>>({})
const submitting = ref(false)
const localError = ref<string | null>(null)

const presetVoices = computed(() => store.voices.filter((v) => v.type === 'preset'))
const clonedVoices = computed(() => store.voices.filter((v) => v.type === 'cloned'))

watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    localError.value = null
    submitting.value = false
    const next: Record<string, string> = {}
    for (const role of props.roles) {
      const first = store.orderedSegments.find((s) => s.speaker_name === role.name)
      next[role.name] = first?.voice_id ?? ''
    }
    mapping.value = next
  },
)

async function submit() {
  if (submitting.value) return
  localError.value = null
  const missing = props.roles.filter((r) => !mapping.value[r.name])
  if (missing.length) {
    localError.value = `请为这些角色选择音色：${missing.map((r) => r.name).join('、')}`
    return
  }
  submitting.value = true
  try {
    await store.bindRoleVoices({ ...mapping.value })
    visible.value = false
    ElMessage.success('已按角色批量绑定音色，受影响的片段需重新生成。')
  } catch (err) {
    localError.value = errorMessage(err, '批量绑定失败')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <el-dialog v-model="visible" title="按角色批量绑定音色" width="560px" append-to-body>
    <div class="role-dialog">
      <p class="dialog-desc">
        同一角色的所有片段会一次切换到所选音色。已经生成的片段会标记为「待更新」，只重新生成受影响的片段即可。
      </p>
      <div class="role-list">
        <div v-for="(role, index) in roles" :key="role.name" class="role-row" :class="toneClass(role.name)">
          <div class="role-info">
            <span class="role-avatar">{{ role.name.slice(0, 1) }}</span>
            <div>
              <div class="role-name">{{ role.name }}</div>
              <div class="role-count">{{ role.count }} 个片段</div>
            </div>
          </div>
          <el-select
            v-model="mapping[role.name]"
            placeholder="选择音色"
            class="role-select"
            :data-testid="`role-select-${index}`"
          >
            <el-option-group label="预设音色">
              <el-option v-for="v in presetVoices" :key="v.id" :label="v.name" :value="v.id" />
            </el-option-group>
            <el-option-group v-if="clonedVoices.length" label="我的克隆音色">
              <el-option v-for="v in clonedVoices" :key="v.id" :label="v.name" :value="v.id" />
            </el-option-group>
          </el-select>
        </div>
      </div>
      <div v-if="localError" class="dialog-error" role="alert">
        <el-icon><WarningFilled /></el-icon><span>{{ localError }}</span>
      </div>
    </div>
    <template #footer>
      <div class="dialog-footer">
        <el-button :disabled="submitting" @click="visible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="role-bind-submit" @click="submit">
          <el-icon v-if="!submitting" style="margin-right: 5px"><UserFilled /></el-icon>应用角色配音
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.dialog-desc {
  margin: 0 0 14px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-2);
}
.role-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 360px;
  overflow-y: auto;
  padding-right: 2px;
}
.role-row {
  --tone: var(--accent);
  --tone-rgb: 245, 180, 92;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.025);
}
.role-info {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.role-avatar {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--tone);
  background: rgba(var(--tone-rgb), 0.13);
  border: 1px solid rgba(var(--tone-rgb), 0.24);
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 700;
  flex-shrink: 0;
}
.role-name {
  font-size: 13.5px;
  font-weight: 680;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.role-count {
  font-size: 11px;
  color: var(--muted);
}
.role-select {
  width: 190px;
  flex-shrink: 0;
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
}
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
@media (max-width: 520px) {
  .role-row {
    flex-direction: column;
    align-items: stretch;
  }
  .role-select {
    width: 100%;
  }
}
</style>
