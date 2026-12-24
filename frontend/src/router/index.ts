import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    {
      path: '/',
      name: 'projects',
      component: () => import('@/views/ProjectsView.vue'),
      meta: { title: '项目' },
    },
    {
      path: '/projects/:id',
      name: 'workspace',
      component: () => import('@/views/WorkspaceView.vue'),
      meta: { title: '声音工作台' },
    },
    {
      path: '/voices',
      name: 'voices',
      component: () => import('@/views/VoicesView.vue'),
      meta: { title: '音色库' },
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.afterEach((to) => {
  const title = typeof to.meta.title === 'string' ? to.meta.title : ''
  document.title = title ? `${title} · AI 声音模仿器` : 'AI 声音模仿器'
})

export default router
