<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { projectsApi } from '../api/client'
import ScheduleEditor from './ScheduleEditor.vue'

const props = defineProps({
  type: { type: String, required: true },        // 'seed' | 'nurture'
  defaultConfig: { type: Object, required: true },
})

const projects = ref([])
const defaultSchedule = ref({})
const loading = ref(false)

const dialogVisible = ref(false)
const editingId = ref(null)
const form = reactive({ name: '', config: {}, schedule: {}, enabled: false })

async function load() {
  loading.value = true
  try {
    const d = await projectsApi.list(props.type)
    projects.value = d.projects || []
    defaultSchedule.value = (d.default_schedules || {})[props.type] || {}
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

function openNew() {
  editingId.value = null
  form.name = ''
  form.config = JSON.parse(JSON.stringify(props.defaultConfig))
  form.schedule = JSON.parse(JSON.stringify(defaultSchedule.value))
  form.enabled = false
  dialogVisible.value = true
}

function openEdit(p) {
  editingId.value = p.id
  form.name = p.name
  form.config = JSON.parse(JSON.stringify({ ...props.defaultConfig, ...p.config }))
  form.schedule = JSON.parse(JSON.stringify(p.schedule || defaultSchedule.value))
  form.enabled = p.enabled
  dialogVisible.value = true
}

async function save() {
  if (!form.name.trim()) return ElMessage.warning('請填項目名')
  const payload = { name: form.name, config: form.config, schedule: form.schedule, enabled: form.enabled }
  try {
    if (editingId.value) await projectsApi.update(editingId.value, payload)
    else await projectsApi.create({ type: props.type, ...payload })
    ElMessage.success('已保存')
    dialogVisible.value = false
    load()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function del(p) {
  try {
    await ElMessageBox.confirm(`刪除項目「${p.name}」？`, '確認', { type: 'warning' })
  } catch { return }
  await projectsApi.remove(p.id)
  ElMessage.success('已刪除')
  load()
}

async function toggle(p) {
  // 啟用「實發」種草項目前確認，防止誤開自動真實發布
  if (!p.enabled && p.type === 'seed' && !p.config.dry_run) {
    try {
      await ElMessageBox.confirm(
        `「${p.name}」是【實發】模式，啟用後會按排程自動真實發布評論。確認啟用？`,
        '確認實發', { type: 'warning', confirmButtonText: '確認啟用', cancelButtonText: '取消' },
      )
    } catch { return }
  }
  try {
    await projectsApi.toggle(p.id)
    load()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function runNow(p) {
  try {
    const res = await projectsApi.run(p.id)
    ElMessage.success(`已加入今日排程（${res.enqueued ?? 0} 個任務），將按隊列順序執行，進度見儀表板「今日排程」`)
  } catch (e) {
    ElMessage.error(e.message)
  }
}

function schedSummary(p) {
  const s = p.schedule || {}
  const w = (s.windows || []).length
  const unit = p.type === 'seed' ? '條/天' : '輪/天'
  return [`每天 ${s.daily_count ?? '?'} ${unit}`, w ? `${w} 個時段` : '不限時段'].join(' · ')
}

onMounted(load)
</script>

<template>
  <div>
    <div style="margin-bottom:14px">
      <el-button type="primary" :icon="'Plus'" @click="openNew">新建項目</el-button>
      <el-button :icon="'Refresh'" @click="load">刷新</el-button>
    </div>

    <el-table :data="projects" v-loading="loading" border>
      <el-table-column prop="name" label="項目名" min-width="140" />
      <el-table-column label="啟用" width="90">
        <template #default="{ row }">
          <el-switch :model-value="row.enabled" @change="() => toggle(row)" />
        </template>
      </el-table-column>
      <el-table-column v-if="type === 'seed'" label="模式" width="80">
        <template #default="{ row }">
          <el-tag size="small" effect="dark" :type="row.config.dry_run ? 'info' : 'danger'">
            {{ row.config.dry_run ? '預覽' : '實發' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="賬號" min-width="160">
        <template #default="{ row }">{{ (row.config.accounts || []).join('、') || '—' }}</template>
      </el-table-column>
      <el-table-column label="調度" min-width="200">
        <template #default="{ row }">{{ schedSummary(row) }}</template>
      </el-table-column>
      <el-table-column prop="last_run_at" label="上次運行" width="160">
        <template #default="{ row }">{{ row.last_run_at || '從未' }}</template>
      </el-table-column>
      <el-table-column label="操作" width="240" fixed="right">
        <template #default="{ row }">
          <el-button size="small" type="primary" @click="runNow(row)">立即運行</el-button>
          <el-button size="small" @click="openEdit(row)">編輯</el-button>
          <el-button size="small" type="danger" @click="del(row)">刪除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-alert type="info" :closable="false" style="margin-top:12px"
      title="啟用後系統自動把「每日數量」分散到活躍時段執行；「立即運行」會加入今日排程。所有任務在儀表板「今日排程」可視化、按隊列順序執行（共享瀏覽器，不會互相打架）。" />

    <!-- 新建/編輯彈窗 -->
    <el-dialog v-model="dialogVisible" :title="editingId ? '編輯項目' : '新建項目'" width="640px" top="6vh">
      <el-form label-width="92px">
        <el-form-item label="項目名"><el-input v-model="form.name" /></el-form-item>
        <slot name="config" :config="form.config" />
        <el-divider content-position="left">調度（運營視角：設每日數量，系統自動排程）</el-divider>
        <ScheduleEditor v-model="form.schedule"
          :daily-label="type === 'seed' ? '每日評論數' : '每日輪數'"
          :daily-unit="type === 'seed' ? '條' : '輪'" />
        <el-form-item label="啟用調度" style="margin-top:12px">
          <el-switch v-model="form.enabled" />
          <span class="hint">開啟後到時段自動運行（app 需保持運行）</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.runcard { margin-top: 14px; }
.taskblk { margin-bottom: 10px; }
.taskhead { display: flex; align-items: center; gap: 10px; margin-bottom: 4px; }
.rsum { color: #909399; font-size: 13px; }
.log { font-family: monospace; font-size: 12px; max-height: 200px; overflow-y: auto; background: #1f2329; color: #d0d3d8; padding: 8px; border-radius: 4px; }
.log .err { color: #f56c6c; }
.hint { color: #909399; font-size: 12px; margin-left: 10px; }
</style>
