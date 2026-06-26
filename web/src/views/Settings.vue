<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { accountsApi, settingsApi } from '../api/client'

const settings = ref({ api_key: '', api_base_url: '', model: '', api_key_set: false })
const savingSettings = ref(false)
const testing = ref(false)
const testResult = ref(null)   // { ok, model, reply, error }

async function loadSettings() {
  try {
    settings.value = await settingsApi.get()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function saveSettings() {
  savingSettings.value = true
  try {
    const payload = { api_base_url: settings.value.api_base_url, model: settings.value.model }
    // 只有當用戶輸入了新的（非掩碼）key 才提交
    if (settings.value.api_key && !settings.value.api_key.endsWith('…')) {
      payload.api_key = settings.value.api_key
    }
    settings.value = await settingsApi.update(payload)
    ElMessage.success('設定已保存')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    savingSettings.value = false
  }
}

async function testConn() {
  testing.value = true
  testResult.value = null
  try {
    // 先保存（含新輸入的 key），再測試，確保測的是當前配置
    await saveSettings()
    testResult.value = await settingsApi.test()
    if (testResult.value.ok) ElMessage.success('API 連接成功')
    else ElMessage.error('API 連接失敗')
  } catch (e) {
    testResult.value = { ok: false, error: e.message }
  } finally {
    testing.value = false
  }
}

const loading = ref(false)
const accounts = ref([])
const rowBusy = ref({})

const addVisible = ref(false)
const addForm = ref({ name: '', description: '', proxy: '', ss_node_text: '' })
const nodeTesting = ref(false)
const nodeTestResult = ref(null)   // { ok, exit_ip, error, node }

// 代理線路彈窗（給已有賬號設/換節點）
const proxyDialog = ref(false)
const proxyTarget = ref('')
const proxyForm = ref({ ss_node_text: '', proxy: '' })

async function testNodeText(text) {
  if (!text || !text.trim()) { ElMessage.warning('請先粘貼線路 JSON / ss://'); return }
  nodeTesting.value = true
  nodeTestResult.value = null
  try {
    nodeTestResult.value = await accountsApi.testNode(text)
    if (nodeTestResult.value.ok) ElMessage.success('節點可用')
    else ElMessage.error('節點測試失敗')
  } catch (e) {
    nodeTestResult.value = { ok: false, error: e.message }
  } finally {
    nodeTesting.value = false
  }
}

function openProxy(row) {
  proxyTarget.value = row.name
  proxyForm.value = { ss_node_text: '', proxy: row.ss_node ? '' : (row.proxy || '') }
  nodeTestResult.value = null
  proxyDialog.value = true
}

async function saveProxy() {
  try {
    if (proxyForm.value.ss_node_text.trim()) {
      await accountsApi.setProxyNode(proxyTarget.value, proxyForm.value.ss_node_text)
      ElMessage.success('已設置節點代理')
    } else {
      await accountsApi.setProxy(proxyTarget.value, proxyForm.value.proxy || '')
      ElMessage.success('已更新代理')
    }
    proxyDialog.value = false
    refresh()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function refresh() {
  loading.value = true
  try {
    const data = await accountsApi.list()
    accounts.value = data.accounts || []
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

function setBusy(name, v) {
  rowBusy.value = { ...rowBusy.value, [name]: v }
}

async function doAdd() {
  if (!addForm.value.name.trim()) {
    ElMessage.warning('請填寫賬號名')
    return
  }
  try {
    await accountsApi.add({ ...addForm.value })
    ElMessage.success('已添加')
    addVisible.value = false
    addForm.value = { name: '', description: '', proxy: '', ss_node_text: '' }
    nodeTestResult.value = null
    refresh()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function doRemove(row) {
  try {
    await ElMessageBox.confirm(`確定刪除賬號「${row.name}」？（瀏覽器 profile 目錄會保留）`, '確認', { type: 'warning' })
  } catch { return }
  try {
    await accountsApi.remove(row.name)
    ElMessage.success('已刪除')
    refresh()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function wrap(row, fn, okMsg) {
  setBusy(row.name, true)
  try {
    const res = await fn()
    if (okMsg) ElMessage.success(okMsg)
    return res
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    setBusy(row.name, false)
  }
}

const loginTimers = {}

async function login(row) {
  setBusy(row.name, true)
  try {
    const res = await accountsApi.login(row.name)
    ElMessage.success('已彈出登錄窗口，請在瀏覽器中完成登錄，系統會自動檢測')
    clearInterval(loginTimers[row.name])
    loginTimers[row.name] = setInterval(async () => {
      try {
        const t = await accountsApi.task(res.task_id)
        if (t.status !== 'running') {
          clearInterval(loginTimers[row.name])
          setBusy(row.name, false)
          if (t.status === 'completed') ElMessage.success(t.result?.username ? `登錄成功：@${t.result.username}` : '登錄完成')
          else ElMessage.error(t.error || '登錄失敗')
          refresh()
        }
      } catch { /* keep */ }
    }, 3000)
  } catch (e) {
    ElMessage.error(e.message)
    setBusy(row.name, false)
  }
}

async function openBrowser(row) {
  setBusy(row.name, true)
  try {
    await accountsApi.open(row.name)
    ElMessage.success('已打開瀏覽器窗口，可手動發帖/操作；完成後直接關閉該窗口即可')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    setBusy(row.name, false)
  }
}

async function verify(row) {
  const res = await wrap(row, () => accountsApi.verify(row.name))
  if (!res) return
  if (res.verified) ElMessage.success(res.message)
  else ElMessage.warning(res.message)
  refresh()
}


function statusTag(s) {
  return { logged_in: 'success', new: 'info', error: 'danger' }[s] || 'info'
}
function statusText(s) {
  return { logged_in: '已登錄', new: '未登錄', error: '異常' }[s] || s
}

onMounted(() => { refresh(); loadSettings() })
</script>

<template>
  <div>
    <el-card shadow="never" class="settings-card" header="API 配置（種草生成評論用）">
      <el-form :model="settings" label-width="110px" style="max-width:640px">
        <el-form-item label="API Key">
          <el-input v-model="settings.api_key" type="password" show-password
                    :placeholder="settings.api_key_set ? '已設置（留空不修改）' : '請輸入 API Key'" />
        </el-form-item>
        <el-form-item label="API Base URL">
          <el-input v-model="settings.api_base_url" placeholder="https://your-gateway.example/api" />
        </el-form-item>
        <el-form-item label="模型">
          <el-input v-model="settings.model" placeholder="claude-sonnet-4-6" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="savingSettings" @click="saveSettings">保存設定</el-button>
          <el-button :loading="testing" @click="testConn">測試連接</el-button>
        </el-form-item>
        <el-form-item v-if="testResult">
          <el-alert
            :type="testResult.ok ? 'success' : 'error'"
            :closable="false"
            show-icon
            style="width:100%"
          >
            <template v-if="testResult.ok">
              連接成功 · 模型 {{ testResult.model }} · 回覆：{{ testResult.reply }}
            </template>
            <template v-else>
              連接失敗：{{ testResult.error }}
            </template>
          </el-alert>
        </el-form-item>
      </el-form>
    </el-card>

    <div class="toolbar">
      <el-button type="primary" :icon="'Plus'" @click="addVisible = true">添加賬號</el-button>
      <el-button :icon="'Refresh'" @click="refresh">刷新</el-button>
    </div>

    <el-table :data="accounts" v-loading="loading" border style="width: 100%">
      <el-table-column prop="name" label="賬號名" width="140" />
      <el-table-column label="Threads 用戶名" width="180">
        <template #default="{ row }">
          <span v-if="row.username">@{{ row.username }}</span>
          <span v-else style="color:#c0c4cc">—</span>
        </template>
      </el-table-column>
      <el-table-column label="狀態" width="100">
        <template #default="{ row }">
          <el-tag :type="statusTag(row.status)" size="small">{{ statusText(row.status) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="瀏覽器" width="90">
        <template #default="{ row }">
          <el-tag :type="row.browser_running ? 'success' : 'info'" size="small">
            {{ row.browser_running ? '運行中' : '未啟動' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="代理" min-width="200" show-overflow-tooltip>
        <template #default="{ row }">{{ row.proxy_source || '直連' }}</template>
      </el-table-column>
      <el-table-column label="操作" width="400" fixed="right">
        <template #default="{ row }">
          <el-button size="small" type="primary" :loading="rowBusy[row.name]" @click="login(row)">登錄</el-button>
          <el-button size="small" type="success" :loading="rowBusy[row.name]" @click="openBrowser(row)">打開</el-button>
          <el-button size="small" :loading="rowBusy[row.name]" @click="verify(row)">驗證</el-button>
          <el-button size="small" @click="openProxy(row)">代理</el-button>
          <el-button size="small" type="danger" @click="doRemove(row)">刪除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-alert
      title="登錄流程：點「登錄」彈出 CloakBrowser 窗口 → 手動完成 Instagram 登錄 → 系統自動檢測並抓取 @username（cookie 持久化，之後可直接「驗證」）。"
      type="info" :closable="false" style="margin-top: 16px"
    />

    <el-dialog v-model="addVisible" title="添加賬號" width="560px">
      <el-form :model="addForm" label-width="92px">
        <el-form-item label="賬號名"><el-input v-model="addForm.name" placeholder="本地標識，如 賬號1" /></el-form-item>
        <el-form-item label="備註"><el-input v-model="addForm.description" /></el-form-item>
        <el-form-item label="代理線路">
          <el-input v-model="addForm.ss_node_text" type="textarea" :rows="5"
            placeholder='把 VPN 線路的 JSON 直接貼這裡（推薦），例如：&#10;{"title":"韩国出口","host":"...","port":"62004","method":"aes-256-gcm","password":"...","type":"Shadowsocks"}&#10;也支持 ss:// 鏈接' />
        </el-form-item>
        <el-form-item label=" ">
          <el-button size="small" :loading="nodeTesting" @click="testNodeText(addForm.ss_node_text)">測試線路</el-button>
          <span v-if="nodeTestResult" :style="{color: nodeTestResult.ok ? '#67c23a' : '#f56c6c', marginLeft:'10px', fontSize:'13px'}">
            {{ nodeTestResult.ok ? `可用 · 出口IP ${nodeTestResult.exit_ip}` : `失敗：${nodeTestResult.error}` }}
          </span>
        </el-form-item>
        <el-form-item label="或手填代理">
          <el-input v-model="addForm.proxy" placeholder="socks5://127.0.0.1:1080（已貼線路則留空）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="addVisible = false">取消</el-button>
        <el-button type="primary" @click="doAdd">確定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="proxyDialog" :title="`代理 — ${proxyTarget}`" width="560px">
      <el-form :model="proxyForm" label-width="92px">
        <el-form-item label="代理線路">
          <el-input v-model="proxyForm.ss_node_text" type="textarea" :rows="5"
            placeholder="粘貼新的 VPN 線路 JSON / ss:// 來換節點（留空則用下方手填）" />
        </el-form-item>
        <el-form-item label=" ">
          <el-button size="small" :loading="nodeTesting" @click="testNodeText(proxyForm.ss_node_text)">測試線路</el-button>
          <span v-if="nodeTestResult" :style="{color: nodeTestResult.ok ? '#67c23a' : '#f56c6c', marginLeft:'10px', fontSize:'13px'}">
            {{ nodeTestResult.ok ? `可用 · 出口IP ${nodeTestResult.exit_ip}` : `失敗：${nodeTestResult.error}` }}
          </span>
        </el-form-item>
        <el-form-item label="或手填代理">
          <el-input v-model="proxyForm.proxy" placeholder="socks5://...（留空=直連）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="proxyDialog = false">取消</el-button>
        <el-button type="primary" @click="saveProxy">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.settings-card { margin-bottom: 20px; }
.toolbar { margin-bottom: 16px; }
</style>
