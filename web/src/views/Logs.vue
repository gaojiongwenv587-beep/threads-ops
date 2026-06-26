<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { logsApi } from '../api/client'

const tab = ref('runs')
const runs = ref([])
const comments = ref([])
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const [r, c] = await Promise.all([logsApi.runs(), logsApi.comments()])
    runs.value = r.runs || []
    comments.value = c.comments || []
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

function fmtResult(row) {
  try {
    const r = JSON.parse(row.result || '{}')
    if (r.result) return JSON.stringify(r.result)
    return (r.progress || []).slice(-1)[0] || ''
  } catch { return '' }
}

onMounted(load)
</script>

<template>
  <div>
    <div style="margin-bottom:12px">
      <el-button :icon="'Refresh'" @click="load">刷新</el-button>
    </div>
    <el-tabs v-model="tab">
      <el-tab-pane label="運行歷史" name="runs">
        <el-table :data="runs" v-loading="loading" border size="small">
          <el-table-column prop="id" label="#" width="60" />
          <el-table-column prop="type" label="類型" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.type === 'seed' ? 'warning' : 'success'">
                {{ row.type === 'seed' ? '種草' : '養號' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="account" label="賬號" width="120" />
          <el-table-column prop="status" label="狀態" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="{ completed: 'success', failed: 'danger', running: 'warning' }[row.status]">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="params" label="參數" min-width="200" show-overflow-tooltip />
          <el-table-column label="結果" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ fmtResult(row) }}</template>
          </el-table-column>
          <el-table-column prop="started_at" label="開始" width="160" />
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="評論記錄" name="comments">
        <el-table :data="comments" v-loading="loading" border size="small">
          <el-table-column prop="id" label="#" width="60" />
          <el-table-column prop="account" label="賬號" width="120" />
          <el-table-column prop="comment" label="評論" min-width="260" show-overflow-tooltip />
          <el-table-column prop="status" label="狀態" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="{ published: 'success', failed: 'danger', skipped: 'info' }[row.status]">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="priority" label="優先級" width="90" />
          <el-table-column prop="post_url" label="帖子" min-width="200" show-overflow-tooltip />
          <el-table-column prop="created_at" label="時間" width="160" />
        </el-table>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>
