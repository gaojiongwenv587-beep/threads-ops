<script setup>
import { ref, reactive, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { monitorApi, settingsApi } from '../api/client'

const targets = ref([])
const recent = ref([])
const loading = ref(false)
const addForm = reactive({ username: '', note: '' })
const checking = ref(false)

// 實時狀態 + 倒計時
const status = ref({ enabled: false, running: false, phase: 'idle', current: 0, total: 0, next_run_in_sec: null })
const countdown = ref(null)   // 距下一輪秒數，本地每秒遞減
let statusTimer = null, tickTimer = null

async function pollStatus() {
  try {
    const s = await monitorApi.status()
    status.value = s
    countdown.value = s.next_run_in_sec != null ? s.next_run_in_sec : null
  } catch (e) { /* 靜默，不刷屏 */ }
}
function fmtCountdown(sec) {
  if (sec == null) return '—'
  const m = Math.floor(sec / 60), s = sec % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}
const liveText = computed(() => {
  const s = status.value
  if (!s.running) return ''
  if (s.phase === 'opening') return '打開瀏覽器'
  if (s.phase === 'scraping') return `抓取 ${s.current}/${s.total}`
  if (s.phase === 'pushing') return '推送中'
  return ''
})

const cfg = reactive({
  monitor_enabled: false, monitor_interval_min: 4, monitor_jitter_sec: 90, monitor_fetch_n: 15,
  monitor_ai_suggest: true,
  dingtalk_webhook: '', dingtalk_secret: '', dingtalk_keyword: '', dingtalk_at_mobile: '',
  monitor_node_set: false, dingtalk_secret_set: false,
})
const bulkHandles = ref('')
const nodeText = ref('')
const nodeTesting = ref(false)
const nodeResult = ref(null)
const saving = ref(false)
const pushing = ref(false)

async function refreshTables() {
  // 靜默刷新：只更新目標/最近動態兩張表，不重載設置表單、不閃 loading
  try {
    const [t, r] = await Promise.all([monitorApi.targets(), monitorApi.recent(30)])
    targets.value = t.targets || []
    recent.value = r.posts || []
  } catch (e) { /* 靜默 */ }
}

async function load() {
  loading.value = true
  try {
    const [t, r, s] = await Promise.all([monitorApi.targets(), monitorApi.recent(30), settingsApi.get()])
    targets.value = t.targets || []
    recent.value = r.posts || []
    Object.assign(cfg, {
      monitor_enabled: !!s.monitor_enabled, monitor_interval_min: s.monitor_interval_min ?? 4,
      monitor_jitter_sec: s.monitor_jitter_sec ?? 90, monitor_fetch_n: s.monitor_fetch_n ?? 15,
      monitor_ai_suggest: s.monitor_ai_suggest !== false,
      dingtalk_webhook: s.dingtalk_webhook || '', dingtalk_keyword: s.dingtalk_keyword || '',
      dingtalk_at_mobile: s.dingtalk_at_mobile || '',
      dingtalk_secret: '', monitor_node_set: !!s.monitor_node_set, dingtalk_secret_set: !!s.dingtalk_secret_set,
    })
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

async function addTarget() {
  if (!addForm.username.trim()) return ElMessage.warning('請填 handle')
  try {
    await monitorApi.addTarget({ username: addForm.username, note: addForm.note })
    ElMessage.success('已添加，首輪建立基線（不推歷史帖）')
    addForm.username = ''; addForm.note = ''
    load()
  } catch (e) { ElMessage.error(e.message) }
}

async function bulkAdd() {
  if (!bulkHandles.value.trim()) return ElMessage.warning('請貼入要監控的 handle（一行一個）')
  try {
    const r = await monitorApi.addTargetsBulk(bulkHandles.value)
    ElMessage.success(`已添加 ${r.added.length} 個${r.skipped.length ? `，跳過 ${r.skipped.length} 個（已存在）` : ''}`)
    bulkHandles.value = ''
    load()
  } catch (e) { ElMessage.error(e.message) }
}

async function toggleTarget(row) {
  try { await monitorApi.updateTarget(row.id, { enabled: !row.enabled }); load() }
  catch (e) { ElMessage.error(e.message) }
}

async function delTarget(row) {
  try { await ElMessageBox.confirm(`不再監控 @${row.username}？`, '確認', { type: 'warning' }) } catch { return }
  await monitorApi.removeTarget(row.id); ElMessage.success('已刪除'); load()
}

async function testNode() {
  if (!nodeText.value.trim()) return ElMessage.warning('請貼線路 JSON / ss://')
  nodeTesting.value = true; nodeResult.value = null
  try {
    nodeResult.value = await monitorApi.testNode(nodeText.value)
    if (nodeResult.value.ok) ElMessage.success('節點可用')
  } catch (e) { nodeResult.value = { ok: false, error: e.message } }
  finally { nodeTesting.value = false }
}

async function saveNode() {
  if (!nodeText.value.trim()) return ElMessage.warning('請先貼線路')
  try {
    await monitorApi.setNode(nodeText.value)
    ElMessage.success('監控節點已設置')
    nodeText.value = ''; load()
  } catch (e) { ElMessage.error(e.message) }
}

async function saveCfg() {
  saving.value = true
  try {
    const payload = {
      monitor_enabled: cfg.monitor_enabled, monitor_interval_min: cfg.monitor_interval_min,
      monitor_jitter_sec: cfg.monitor_jitter_sec, monitor_fetch_n: cfg.monitor_fetch_n,
      monitor_ai_suggest: cfg.monitor_ai_suggest,
      dingtalk_webhook: cfg.dingtalk_webhook, dingtalk_keyword: cfg.dingtalk_keyword,
      dingtalk_at_mobile: cfg.dingtalk_at_mobile,
    }
    if (cfg.dingtalk_secret && !cfg.dingtalk_secret.endsWith('…')) payload.dingtalk_secret = cfg.dingtalk_secret
    await settingsApi.update(payload)
    ElMessage.success('設定已保存')
    load()
  } catch (e) { ElMessage.error(e.message) } finally { saving.value = false }
}

async function testPush() {
  pushing.value = true
  try { await monitorApi.testPush(); ElMessage.success('已發送測試推送，去釘釘群看看') }
  catch (e) { ElMessage.error(e.message) } finally { pushing.value = false }
}

async function checkNow() {
  checking.value = true
  try {
    const r = await monitorApi.checkNow()
    ElMessage.success(r.message || '已觸發後台檢查')
    let n = 0
    const iv = setInterval(() => { load(); if (++n >= 6) clearInterval(iv) }, 15000)
  } catch (e) { ElMessage.error(e.message) } finally { checking.value = false }
}

let dataTimer = null
onMounted(() => {
  load()
  pollStatus()
  statusTimer = setInterval(pollStatus, 2000)
  tickTimer = setInterval(() => {
    if (countdown.value != null && countdown.value > 0) countdown.value--
  }, 1000)
  dataTimer = setInterval(refreshTables, 15000)  // 目標/最近動態表自動刷新，新目標建好基線即時可見
})
onUnmounted(() => { clearInterval(statusTimer); clearInterval(tickTimer); clearInterval(dataTimer) })
</script>

<template>
  <div>
    <el-alert type="info" :closable="false" style="margin-bottom:14px"
      title="監控別人的公開賬號：匿名只讀（不登錄、不碰運營賬號），發現新帖/轉發推釘釘。需先配監控代理節點 + 釘釘，並打開「監控總開關」。" />

    <!-- 監控設定 -->
    <el-card shadow="never" class="card" header="監控設定">
      <el-form label-width="110px">
        <el-form-item label="監控代理">
          <div style="width:100%">
            <el-input v-model="nodeText" type="textarea" :rows="3"
              :placeholder="cfg.monitor_node_set ? '已設置節點（貼新線路可更換）' : '貼 VPN 線路 JSON / ss:// 鏈接'" />
            <div style="margin-top:6px">
              <el-button size="small" :loading="nodeTesting" @click="testNode">測試線路</el-button>
              <el-button size="small" type="primary" @click="saveNode">設為監控節點</el-button>
              <span v-if="nodeResult" :style="{marginLeft:'10px',fontSize:'13px',color: nodeResult.ok?'#67c23a':'#f56c6c'}">
                {{ nodeResult.ok ? `可用 · 出口IP ${nodeResult.exit_ip}` : `失敗：${nodeResult.error}` }}
              </span>
              <el-tag v-if="cfg.monitor_node_set" size="small" type="success" style="margin-left:10px">已配置</el-tag>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="釘釘 Webhook"><el-input v-model="cfg.dingtalk_webhook" placeholder="釘釘機器人 webhook URL" /></el-form-item>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="加簽 secret">
            <el-input v-model="cfg.dingtalk_secret" type="password" show-password
              :placeholder="cfg.dingtalk_secret_set ? '已設置（留空不改）' : '加簽模式填，否則留空'" />
          </el-form-item></el-col>
          <el-col :span="12"><el-form-item label="關鍵詞">
            <el-input v-model="cfg.dingtalk_keyword" placeholder="關鍵詞模式填，否則留空" />
          </el-form-item></el-col>
        </el-row>
        <el-form-item label="@我手機號">
          <el-input v-model="cfg.dingtalk_at_mobile" placeholder="你釘釘綁定的手機號，每條消息會 @你（留空則不 @）" />
        </el-form-item>
        <el-form-item label="AI 建議評論">
          <el-switch v-model="cfg.monitor_ai_suggest" />
          <span style="margin-left:10px;font-size:12px;color:#909399">監控到對方「回覆」時，額外推一條 賬號風格建議評論（吸取對方優點→你的口吻，金額用 xxxx；需已在「設定」配好 AI 憑證）</span>
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="6"><el-form-item label="輪詢間隔(分)"><el-input-number v-model="cfg.monitor_interval_min" :min="1" :max="120" controls-position="right" style="width:100%" /></el-form-item></el-col>
          <el-col :span="6"><el-form-item label="抖動(秒)"><el-input-number v-model="cfg.monitor_jitter_sec" :min="0" :max="600" :step="10" controls-position="right" style="width:100%" /></el-form-item></el-col>
          <el-col :span="6"><el-form-item label="每次抓取"><el-input-number v-model="cfg.monitor_fetch_n" :min="5" :max="30" controls-position="right" style="width:100%" /></el-form-item></el-col>
          <el-col :span="6"><el-form-item label="監控總開關"><el-switch v-model="cfg.monitor_enabled" /></el-form-item></el-col>
        </el-row>
        <el-form-item>
          <el-button type="primary" :loading="saving" @click="saveCfg">保存設定</el-button>
          <el-button :loading="pushing" @click="testPush">測試推送</el-button>
          <el-button type="success" :loading="checking" @click="checkNow">立即檢查一輪</el-button>
          <span class="mon-status">
            <template v-if="status.enabled">下一輪：<b>{{ fmtCountdown(countdown) }}</b></template>
            <span v-else style="color:#c0c4cc">監控未開啟</span>
            <transition name="livefade">
              <span v-if="liveText" class="mon-live">● {{ liveText }}</span>
            </transition>
          </span>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 監控目標 -->
    <el-card shadow="never" class="card" header="監控目標">
      <el-row :gutter="10" style="margin-bottom:10px">
        <el-col :span="8"><el-input v-model="addForm.username" placeholder="單個 handle（不帶 @）" /></el-col>
        <el-col :span="10"><el-input v-model="addForm.note" placeholder="備註（這是誰/為什麼盯）" /></el-col>
        <el-col :span="6"><el-button type="primary" :icon="'Plus'" @click="addTarget">添加</el-button></el-col>
      </el-row>
      <el-row :gutter="10" style="margin-bottom:12px">
        <el-col :span="18"><el-input v-model="bulkHandles" type="textarea" :rows="2"
          placeholder="批量：一行一個 handle（或逗號分隔），如&#10;your.clinic&#10;your_clinic" /></el-col>
        <el-col :span="6"><el-button :icon="'Upload'" @click="bulkAdd">批量添加</el-button></el-col>
      </el-row>
      <el-table :data="targets" v-loading="loading" border size="small">
        <el-table-column label="目標" min-width="160"><template #default="{ row }">@{{ row.username }}</template></el-table-column>
        <el-table-column prop="note" label="備註" min-width="140" show-overflow-tooltip />
        <el-table-column label="啟用" width="80"><template #default="{ row }"><el-switch :model-value="!!row.enabled" @change="() => toggleTarget(row)" /></template></el-table-column>
        <el-table-column label="基線" width="80"><template #default="{ row }"><el-tag size="small" :type="row.baseline_done?'success':'info'">{{ row.baseline_done?'已建':'待建' }}</el-tag></template></el-table-column>
        <el-table-column prop="last_checked_at" label="最近檢查" width="160"><template #default="{ row }">{{ row.last_checked_at || '—' }}</template></el-table-column>
        <el-table-column prop="last_new_at" label="最近新帖" width="160"><template #default="{ row }">{{ row.last_new_at || '—' }}</template></el-table-column>
        <el-table-column label="操作" width="80"><template #default="{ row }"><el-button size="small" type="danger" @click="delTarget(row)">刪除</el-button></template></el-table-column>
      </el-table>
    </el-card>

    <!-- 最近動態 -->
    <el-card shadow="never" class="card" header="最近抓到的動態">
      <el-table :data="recent" size="small" border>
        <el-table-column label="目標" width="140"><template #default="{ row }">@{{ row.target_username }}</template></el-table-column>
        <el-table-column label="類型" width="80"><template #default="{ row }">
          <el-tag size="small" :type="row.kind==='reply'?'warning':'success'">{{ row.kind==='reply'?'回覆':'帖子' }}</el-tag>
        </template></el-table-column>
        <el-table-column label="內容" min-width="300" show-overflow-tooltip><template #default="{ row }">
          <span v-if="row.kind==='reply'" style="color:#909399">↩︎ 回 @{{ row.parent_author }}：{{ (row.parent_text||'').slice(0,20) }} | </span>{{ row.text }}
        </template></el-table-column>
        <el-table-column label="推送" width="80"><template #default="{ row }"><el-tag size="small" :type="row.notified?'success':'info'">{{ row.notified?'已推':'待推' }}</el-tag></template></el-table-column>
        <el-table-column prop="first_seen_at" label="首次發現" width="160" />
      </el-table>
    </el-card>
  </div>
</template>

<style scoped>
.card { margin-bottom: 16px; }
.mon-status { margin-left: 14px; font-size: 13px; color: #606266; }
.mon-live {
  margin-left: 10px; color: #67c23a; font-weight: 600; display: inline-block;
  animation: monfloat 1.2s ease-in-out infinite;
}
@keyframes monfloat {
  0%, 100% { transform: translateY(0); opacity: .7; }
  50% { transform: translateY(-3px); opacity: 1; }
}
.livefade-enter-active, .livefade-leave-active { transition: opacity .3s; }
.livefade-enter-from, .livefade-leave-to { opacity: 0; }
</style>
