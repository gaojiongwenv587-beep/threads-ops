<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { accountsApi, logsApi, planApi } from '../api/client'

const accounts = ref([])
const report = ref({ total: {}, by_type: {}, by_account: {}, weekday: '', date: '' })
const slots = ref([])
const expanded = ref({})
let timer = null

async function loadStatic() {
  try {
    const [a, r] = await Promise.all([accountsApi.list(), logsApi.report()])
    accounts.value = a.accounts || []
    report.value = r
  } catch { /* ignore */ }
}

async function loadPlan() {
  try {
    const d = await planApi.list()
    slots.value = d.slots || []
  } catch { /* ignore */ }
}

const TYPE = { seed: '種草', nurture: '養號' }
const ST = { pending: 'info', running: 'warning', completed: 'success', failed: 'danger', skipped: '' }
const ST_TXT = { pending: '等待中', running: '執行中', completed: '完成', failed: '失敗', skipped: '已跳過' }

function hhmm(iso) { return iso ? iso.slice(11, 16) : '' }
function slotResult(s) {
  const r = s.result
  if (!r || typeof r !== 'object') return ''
  if (s.type === 'seed') {
    const map = { published: '已發布', dry_run: '預覽', failed: '發布失敗', no_candidate: '無候選', gen_failed: '生成失敗' }
    return (map[r.status] || r.status || '') + (r.comment ? `：${r.comment}` : '')
  }
  return `看${r.posts_seen ?? 0}·讚${r.liked ?? 0}·評${r.commented ?? 0}`
}

onMounted(() => {
  loadStatic(); loadPlan()
  timer = setInterval(loadPlan, 3000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div>
    <el-row :gutter="16">
      <el-col :span="6"><el-card shadow="never"><div class="stat"><div class="num">{{ accounts.length }}</div><div class="label">賬號總數</div></div></el-card></el-col>
      <el-col :span="6"><el-card shadow="never"><div class="stat"><div class="num">{{ accounts.filter(a => a.status === 'logged_in').length }}</div><div class="label">已登錄</div></div></el-card></el-col>
      <el-col :span="6"><el-card shadow="never"><div class="stat"><div class="num">{{ report.by_type?.nurture?.liked ?? 0 }}</div><div class="label">今日點讚</div></div></el-card></el-col>
      <el-col :span="6"><el-card shadow="never"><div class="stat"><div class="num">{{ report.by_type?.seed?.published ?? 0 }}</div><div class="label">今日種草發布</div></div></el-card></el-col>
    </el-row>

    <!-- 今日排程（隊列） -->
    <el-card shadow="never" style="margin-top:16px">
      <template #header>
        今日排程
        <span style="color:#909399;font-size:12px;margin-left:8px">每 3 秒刷新 · 單隊列順序執行 · 共 {{ slots.length }} 個任務</span>
      </template>
      <el-table :data="slots" size="small" v-if="slots.length">
        <el-table-column label="時刻" width="70"><template #default="{ row }">{{ hhmm(row.scheduled_at) }}</template></el-table-column>
        <el-table-column label="類型" width="70"><template #default="{ row }">
          <el-tag size="small" :type="row.type==='seed'?'warning':'success'">{{ TYPE[row.type]||row.type }}</el-tag>
        </template></el-table-column>
        <el-table-column prop="account" label="賬號" width="110" />
        <el-table-column label="狀態" width="90"><template #default="{ row }">
          <el-tag size="small" :type="ST[row.status]||'info'">{{ ST_TXT[row.status]||row.status }}</el-tag>
        </template></el-table-column>
        <el-table-column label="結果 / 進度"><template #default="{ row }">
          <span v-if="row.status==='running'" class="run">{{ row.progress_last || '執行中…' }}</span>
          <span v-else class="res">{{ slotResult(row) }}</span>
        </template></el-table-column>
      </el-table>
      <el-empty v-else description="今天還沒有排程 —— 去種草/養號頁建項目並啟用，或點「立即運行」" :image-size="60" />
    </el-card>

    <!-- 今日報告 -->
    <el-card shadow="never" style="margin-top:16px">
      <template #header>今日報告（{{ report.date }} {{ report.weekday }}）</template>
      <el-table :data="Object.entries(report.by_account || {}).map(([k,v])=>({account:k,...v}))" size="small">
        <el-table-column prop="account" label="賬號" width="130" />
        <el-table-column prop="runs" label="運行次數" />
        <el-table-column prop="posts_seen" label="瀏覽帖" />
        <el-table-column prop="liked" label="點讚" />
        <el-table-column prop="commented" label="養號評論" />
        <el-table-column prop="published" label="種草發布" />
        <el-table-column prop="errors" label="錯誤" />
      </el-table>
    </el-card>
  </div>
</template>

<style scoped>
.stat { text-align: center; padding: 12px 0; }
.num { font-size: 30px; font-weight: 700; }
.label { color: #909399; margin-top: 6px; }
.run { font-family: monospace; font-size: 12px; color: #e6a23c; }
.res { font-size: 13px; color: #606266; }
</style>
