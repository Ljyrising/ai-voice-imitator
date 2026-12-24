import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, errorMessage } from '@/api/client'
import type { Health } from '@/types'

export const useAppStore = defineStore('app', () => {
  const health = ref<Health | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  let pending: Promise<void> | null = null

  const isMock = computed(() => health.value?.is_mock === true)
  const providerLabel = computed(() => {
    if (!health.value) return '检测中'
    if (health.value.is_mock) return 'Mock 测试音'
    if (health.value.provider === 'cosyvoice3') return health.value.provider_ready ? 'CosyVoice 3' : 'CosyVoice 未就绪'
    return health.value.provider_name || health.value.provider
  })
  const healthOk = computed(() => health.value?.status === 'ok')

  async function loadHealth(force = false): Promise<void> {
    if (loading.value && pending) return pending
    if (health.value && !force) return
    loading.value = true
    error.value = null
    pending = (async () => {
      try {
        health.value = await api.health()
      } catch (err) {
        error.value = errorMessage(err, '无法连接后端服务')
      } finally {
        loading.value = false
        pending = null
      }
    })()
    return pending
  }

  return { health, loading, error, isMock, providerLabel, healthOk, loadHealth }
})
