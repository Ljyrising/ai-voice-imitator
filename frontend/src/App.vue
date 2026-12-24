<script setup lang="ts">
import { onMounted } from 'vue'
import { RouterLink, RouterView } from 'vue-router'
import { Cpu, RefreshRight, WarningFilled } from '@element-plus/icons-vue'
import { useAppStore } from '@/stores/app'

const appStore = useAppStore()

onMounted(() => {
  void appStore.loadHealth()
})

function retryHealth() {
  void appStore.loadHealth(true)
}
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="topbar-inner">
        <RouterLink to="/" class="brand" aria-label="AI 声音模仿器 首页">
          <span class="brand-mark" aria-hidden="true">
            <i v-for="n in 5" :key="n" :style="{ height: `${[10, 20, 14, 24, 12][n - 1]}px` }" />
          </span>
          <span class="brand-text">
            <strong>AI 声音模仿器</strong>
            <small>LOCAL VOICE STUDIO</small>
          </span>
        </RouterLink>

        <nav class="main-nav" aria-label="主导航">
          <RouterLink to="/" exact-active-class="is-active" class="nav-link">项目</RouterLink>
          <RouterLink to="/voices" active-class="is-active" class="nav-link">音色库</RouterLink>
        </nav>

        <div class="topbar-right">
          <button
            v-if="appStore.health"
            class="engine-pill"
            :class="{ 'is-mock': appStore.health.is_mock, 'is-degraded': appStore.health.status !== 'ok' }"
            type="button"
            :title="appStore.health.warnings.join('；') || appStore.health.provider_name"
            data-testid="engine-pill"
          >
            <span class="status-dot" />
            <span>{{ appStore.providerLabel }}</span>
            <span v-if="appStore.health.gpu.available" class="engine-gpu">
              <el-icon><Cpu /></el-icon>
              GPU
            </span>
          </button>
          <button
            v-else-if="appStore.loading"
            class="engine-pill"
            type="button"
            disabled
          >
            <span class="status-dot is-pulsing" />
            <span>检测环境…</span>
          </button>
          <a class="docs-link" href="/api/docs" target="_blank" rel="noopener">API 文档</a>
        </div>
      </div>
    </header>

    <div v-if="appStore.error" class="offline-strip" role="alert">
      <div class="offline-inner">
        <span class="offline-text">
          <el-icon><WarningFilled /></el-icon>
          后端服务未连接：{{ appStore.error }}
        </span>
        <button class="btn-ghost btn-small" type="button" @click="retryHealth">
          <el-icon><RefreshRight /></el-icon>
          重新检测
        </button>
      </div>
    </div>

    <div
      v-else-if="appStore.health && appStore.health.warnings.length"
      class="notice-strip"
      :class="{ 'is-mock': appStore.health.is_mock }"
      role="status"
      data-testid="mode-notice"
    >
      <div class="notice-inner">
        <span class="notice-tag">{{ appStore.health.is_mock ? 'MOCK 模式' : '环境提示' }}</span>
        <span class="notice-text">{{ appStore.health.warnings[0] }}</span>
      </div>
    </div>

    <main class="page-shell">
      <RouterView />
    </main>
  </div>
</template>
