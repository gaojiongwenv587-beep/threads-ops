import { createRouter, createWebHistory } from 'vue-router'

import Dashboard from '../views/Dashboard.vue'
import Seed from '../views/Seed.vue'
import Nurture from '../views/Nurture.vue'
import Settings from '../views/Settings.vue'
import Logs from '../views/Logs.vue'
import Profiles from '../views/Profiles.vue'
import Monitor from '../views/Monitor.vue'
import CommentReport from '../views/CommentReport.vue'

const routes = [
  { path: '/', redirect: '/dashboard' },
  { path: '/dashboard', name: 'dashboard', component: Dashboard, meta: { title: '儀表板' } },
  { path: '/seed', name: 'seed', component: Seed, meta: { title: '種草流水線' } },
  { path: '/profiles', name: 'profiles', component: Profiles, meta: { title: '種草檔案' } },
  { path: '/nurture', name: 'nurture', component: Nurture, meta: { title: '養號管理' } },
  { path: '/monitor', name: 'monitor', component: Monitor, meta: { title: '監控' } },
  { path: '/comment-report', name: 'comment-report', component: CommentReport, meta: { title: '評論分析' } },
  { path: '/settings', name: 'settings', component: Settings, meta: { title: '設定' } },
  { path: '/logs', name: 'logs', component: Logs, meta: { title: '日誌' } },
]

export default createRouter({
  history: createWebHistory(),
  routes,
})
