<script setup>
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { commentReportApi } from '../api/client'

const accounts = ref([])
const selected = ref([])
const newUsername = ref('')
const newNote = ref('')
const adding = ref(false)

const readerOptions = ref([])
const reader = ref('')
const range = ref('week')       // week | month
const generating = ref(false)
const taskId = ref('')
const progress = ref([])
const taskStatus = ref('')     // '' | running | completed | failed
const resultFile = ref('')
const errorMsg = ref('')
const runs = ref([])
let pollTimer = null

const lastLine = computed(() => progress.value[progress.value.length - 1] || '')
const percent = computed(() => {
  const m = lastLine.value.match(/（(\d+)\/(\d+)）/)
  if (m) return Math.round((Number(m[1]) / Number(m[2])) * 100)
  return taskStatus.value === 'completed' ? 100 : 0
})

async function loadAccounts() {
  const r = await commentReportApi.accounts()
  accounts.value = r.accounts || []
}
async function loadHistory() {
  const r = await commentReportApi.history()
  runs.value = r.runs || []
}
async function loadReaders() {
  const r = await commentReportApi.readers()
  readerOptions.value = r.accounts || []
  reader.value = r.current || (readerOptions.value[0] || '')
}

async function addAccount() {
  const u = newUsername.value.trim()
  if (!u) { ElMessage.warning('請填寫賬號 handle'); return }
  adding.value = true
  try {
    await commentReportApi.addAccount({ username: u, note: newNote.value.trim() })
    newUsername.value = ''; newNote.value = ''
    await loadAccounts()
    ElMessage.success('已加入賬號庫')
  } catch (e) { ElMessage.error(e.message) } finally { adding.value = false }
}

async function toggleEnabled(row) {
  try {
    await commentReportApi.updateAccount(row.id, { enabled: !!row.enabled })
  } catch (e) { ElMessage.error(e.message); row.enabled = row.enabled ? 0 : 1 }
}

async function removeAccount(row) {
  try {
    await ElMessageBox.confirm(`確定移除 @${row.username}？`, '確認', { type: 'warning' })
  } catch { return }
  await commentReportApi.removeAccount(row.id)
  await loadAccounts()
}

function onSelect(rows) { selected.value = rows }

async function generate() {
  if (!reader.value) { ElMessage.warning('請先選擇抓取賬號（已登錄的運營賬號）'); return }
  const ids = selected.value.map((r) => r.id)
  generating.value = true
  taskStatus.value = 'running'
  progress.value = []; resultFile.value = ''; errorMsg.value = ''
  try {
    const r = await commentReportApi.generate({
      account_ids: ids.length ? ids : null,
      range: range.value,
      reader: reader.value,
    })
    taskId.value = r.task_id
    poll()
  } catch (e) {
    ElMessage.error(e.message); generating.value = false; taskStatus.value = 'failed'
  }
}

function poll() {
  clearInterval(pollTimer)
  pollTimer = setInterval(async () => {
    if (!taskId.value) return
    try {
      const t = await commentReportApi.task(taskId.value)
      progress.value = t.progress || []
      taskStatus.value = t.status
      if (t.status === 'completed') {
        resultFile.value = t.result?.filename || ''
        generating.value = false
        clearInterval(pollTimer)
        loadHistory()
      } else if (t.status === 'failed') {
        errorMsg.value = t.error || '生成失敗'
        generating.value = false
        clearInterval(pollTimer)
      }
    } catch (e) { /* 輪詢容錯 */ }
  }, 1500)
}

function download(filename) {
  window.open(commentReportApi.downloadUrl(filename), '_blank')
}

onMounted(() => { loadAccounts(); loadHistory(); loadReaders() })
onUnmounted(() => clearInterval(pollTimer))
</script>

<template>
  <div class="wrap">
    <el-alert type="info" :closable="false" show-icon style="margin-bottom:12px"
      title="抓取賬號庫裡每個賬號自己發的評論，統計 點讚/評論/轉發/分享 四項，按「綜合互動分」排名，生成一份 docx 會議報告（本週 / 本月 二選一）。需選一個已登錄運營賬號作「抓取會話」（匿名有登錄牆只能抓到幾條）。" />

    <el-card shadow="never" style="margin-bottom:16px">
      <template #header>
        <div class="hd">
          <span>賬號庫（永久保存，勾選部分則只分析勾選的；不勾則分析全部啟用賬號）</span>
        </div>
      </template>

      <div class="addbar">
        <el-input v-model="newUsername" placeholder="賬號 handle（可帶@）" style="width:260px"
          @keyup.enter="addAccount" />
        <el-input v-model="newNote" placeholder="備註（可選）" style="width:220px" />
        <el-button type="primary" :loading="adding" @click="addAccount">加入</el-button>
      </div>

      <el-table :data="accounts" size="small" style="margin-top:12px" @selection-change="onSelect">
        <el-table-column type="selection" width="44" />
        <el-table-column prop="username" label="賬號" min-width="160">
          <template #default="{ row }">@{{ row.username }}</template>
        </el-table-column>
        <el-table-column prop="note" label="備註" min-width="160" />
        <el-table-column label="啟用" width="90">
          <template #default="{ row }">
            <el-switch v-model="row.enabled" :active-value="1" :inactive-value="0"
              @change="toggleEnabled(row)" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90">
          <template #default="{ row }">
            <el-button link type="danger" @click="removeAccount(row)">移除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card shadow="never" style="margin-bottom:16px">
      <template #header>生成報告</template>
      <div class="genbar">
        <div class="genrow">
          <span class="lbl">時間範圍</span>
          <el-radio-group v-model="range">
            <el-radio-button label="week">本週（週一→現在）</el-radio-button>
            <el-radio-button label="month">本月（1號→現在，較慢）</el-radio-button>
          </el-radio-group>
        </div>
        <div class="genrow">
          <span class="lbl">抓取賬號</span>
          <el-select v-model="reader" placeholder="選一個已登錄賬號作抓取會話" style="width:240px">
            <el-option v-for="n in readerOptions" :key="n" :label="'@' + n" :value="n" />
          </el-select>
          <span class="hint">匿名有登錄牆只能抓到幾條，需用已登錄賬號會話抓取</span>
        </div>
      </div>
      <el-button type="primary" size="large" :loading="generating" @click="generate"
        style="margin-top:6px">
        生成 docx 報告
      </el-button>
      <span class="hint">
        {{ selected.length ? `將分析勾選的 ${selected.length} 個賬號` : '將分析全部啟用賬號' }}
      </span>

      <div v-if="taskStatus" style="margin-top:16px">
        <el-progress :percentage="percent"
          :status="taskStatus === 'failed' ? 'exception' : (taskStatus === 'completed' ? 'success' : '')" />
        <div class="log">
          <div v-for="(l, i) in progress" :key="i">{{ l }}</div>
        </div>
        <el-alert v-if="taskStatus === 'failed'" type="error" :closable="false" :title="errorMsg"
          style="margin-top:8px" />
        <el-button v-if="resultFile" type="success" style="margin-top:10px"
          @click="download(resultFile)">下載 docx（{{ resultFile }}）</el-button>
      </div>
    </el-card>

    <el-card shadow="never">
      <template #header>歷史報告</template>
      <el-table :data="runs" size="small">
        <el-table-column prop="created_at" label="生成時間" width="180" />
        <el-table-column prop="status" label="狀態" width="100" />
        <el-table-column prop="filename" label="文件" min-width="220" />
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button link type="primary" :disabled="row.status !== 'completed'"
              @click="download(row.filename)">下載</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<style scoped>
.wrap { max-width: 1000px; }
.hd { display: flex; justify-content: space-between; align-items: center; }
.addbar { display: flex; gap: 10px; flex-wrap: wrap; }
.genbar { display: flex; flex-direction: column; gap: 12px; margin-bottom: 8px; }
.genrow { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.lbl { width: 72px; color: #606266; font-size: 13px; }
.hint { margin-left: 12px; color: #909399; font-size: 13px; }
.log { margin-top: 10px; max-height: 220px; overflow-y: auto; background: #f5f7fa;
  border-radius: 6px; padding: 8px 12px; font-size: 12px; color: #606266; line-height: 1.7; }
</style>
