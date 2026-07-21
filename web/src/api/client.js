import axios from 'axios'

const http = axios.create({ baseURL: '/api', timeout: 120000 })

http.interceptors.response.use(
  (resp) => resp.data,
  (err) => {
    const detail = err?.response?.data?.detail || err?.message || '請求失敗'
    return Promise.reject(new Error(detail))
  },
)

export const accountsApi = {
  list: () => http.get('/accounts'),
  add: (payload) => http.post('/accounts', payload),
  remove: (name) => http.delete(`/accounts/${encodeURIComponent(name)}`),
  setProxy: (name, proxy) => http.put(`/accounts/${encodeURIComponent(name)}/proxy`, { proxy }),
  setProxyNode: (name, node_text) => http.put(`/accounts/${encodeURIComponent(name)}/proxy-node`, { node_text }),
  testNode: (node_text) => http.post('/accounts/test-node', { node_text }),
  login: (name) => http.post(`/accounts/${encodeURIComponent(name)}/login`),
  open: (name) => http.post(`/accounts/${encodeURIComponent(name)}/open`),
  task: (taskId) => http.get(`/accounts/task/${taskId}`),
  verify: (name) => http.post(`/accounts/${encodeURIComponent(name)}/verify`),
}

export const seedApi = {
  profiles: () => http.get('/seed/profiles'),
  run: (payload) => http.post('/seed/run', payload),
  task: (id) => http.get(`/seed/task/${id}`),
  tasks: () => http.get('/seed/tasks'),
}

export const nurtureApi = {
  run: (payload) => http.post('/nurture/run', payload),
  task: (id) => http.get(`/nurture/task/${id}`),
  tasks: () => http.get('/nurture/tasks'),
}

export const settingsApi = {
  get: () => http.get('/settings'),
  update: (payload) => http.put('/settings', payload),
  test: () => http.post('/settings/test'),
}

export const projectsApi = {
  list: (type) => http.get('/projects', { params: type ? { type } : {} }),
  create: (payload) => http.post('/projects', payload),
  update: (id, payload) => http.put(`/projects/${id}`, payload),
  remove: (id) => http.delete(`/projects/${id}`),
  run: (id) => http.post(`/projects/${id}/run`),
  toggle: (id) => http.post(`/projects/${id}/toggle`),
}

export const profilesApi = {
  list: () => http.get('/profiles'),
  get: (name) => http.get(`/profiles/${encodeURIComponent(name)}`),
  save: (name, content) => http.put(`/profiles/${encodeURIComponent(name)}`, { content }),
  remove: (name) => http.delete(`/profiles/${encodeURIComponent(name)}`),
  generate: (payload) => http.post('/profiles/generate', payload),
}

export const planApi = {
  list: (date) => http.get('/plan', { params: date ? { date } : {} }),
  regenerate: () => http.post('/plan/regenerate'),
}

export const monitorApi = {
  targets: () => http.get('/monitor/targets'),
  addTarget: (payload) => http.post('/monitor/targets', payload),
  addTargetsBulk: (handles) => http.post('/monitor/targets/bulk', { handles }),
  updateTarget: (id, payload) => http.put(`/monitor/targets/${id}`, payload),
  removeTarget: (id) => http.delete(`/monitor/targets/${id}`),
  recent: (limit) => http.get('/monitor/recent', { params: limit ? { limit } : {} }),
  setNode: (node_text) => http.put('/monitor/node', { node_text }),
  testNode: (node_text) => http.post('/accounts/test-node', { node_text }),
  testPush: () => http.post('/monitor/test-push'),
  checkNow: () => http.post('/monitor/check-now'),
  status: () => http.get('/monitor/status'),
}

export const commentReportApi = {
  accounts: () => http.get('/comment-report/accounts'),
  addAccount: (payload) => http.post('/comment-report/accounts', payload),
  updateAccount: (id, payload) => http.put(`/comment-report/accounts/${id}`, payload),
  removeAccount: (id) => http.delete(`/comment-report/accounts/${id}`),
  readers: () => http.get('/comment-report/readers'),
  generate: (payload) => http.post('/comment-report/generate', payload),
  task: (id) => http.get(`/comment-report/task/${id}`),
  history: () => http.get('/comment-report/history'),
  downloadUrl: (filename) => `/api/comment-report/download/${encodeURIComponent(filename)}`,
}

export const logsApi = {
  runs: (type) => http.get('/logs/runs', { params: type ? { type } : {} }),
  comments: (account) => http.get('/logs/comments', { params: account ? { account } : {} }),
  stats: () => http.get('/logs/stats'),
  tasks: (type) => http.get('/logs/tasks', { params: type ? { type } : {} }),
  report: (date) => http.get('/logs/report', { params: date ? { date } : {} }),
}

export default http
