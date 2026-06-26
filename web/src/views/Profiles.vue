<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { profilesApi } from '../api/client'

const list = ref([])
const loading = ref(false)

// AI 生成
const genVisible = ref(false)
const generating = ref(false)
const gen = reactive({
  name: '', clinic_name: '', handle: '', location: '', category: '醫美',
  menu: '', selling: '', persona: '', language: '繁體中文（台式）', extra: '',
})

// 編輯 / 預覽
const editVisible = ref(false)
const editName = ref('')
const editContent = ref('')
const editTitle = ref('')

async function load() {
  loading.value = true
  try {
    const d = await profilesApi.list()
    list.value = d.profiles || []
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

function openGen() {
  Object.assign(gen, {
    name: '', clinic_name: '', handle: '', location: '', category: '醫美',
    menu: '', selling: '', persona: '', language: '繁體中文（台式）', extra: '',
  })
  genVisible.value = true
}

function buildClinicInfo() {
  const lines = [
    `診所名稱：${gen.clinic_name}`,
    `推廣 @賬號：${gen.handle}`,
    `地點（城市/地區/地標）：${gen.location}`,
    `品類：${gen.category}`,
    `默認語言：${gen.language}`,
    `主打項目 / 菜單：\n${gen.menu}`,
    `賣點：\n${gen.selling}`,
    gen.persona ? `素人人設 / 語氣：${gen.persona}` : '',
    gen.extra ? `補充信息：${gen.extra}` : '',
  ]
  return lines.filter(Boolean).join('\n')
}

async function doGenerate() {
  if (!gen.name.trim()) return ElMessage.warning('請填文件名（如 va_clinic）')
  if (!gen.clinic_name.trim() || !gen.handle.trim()) return ElMessage.warning('請至少填診所名稱與 @賬號')
  generating.value = true
  try {
    const res = await profilesApi.generate({ name: gen.name, clinic_info: buildClinicInfo() })
    ElMessage.success(`已生成 ${res.name}`)
    genVisible.value = false
    await load()
    // 直接打開生成結果供檢查/微調
    openEdit({ name: res.name })
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    generating.value = false
  }
}

async function openEdit(row) {
  try {
    const d = await profilesApi.get(row.name)
    editName.value = d.name
    editContent.value = d.content
    editTitle.value = row.name
    editVisible.value = true
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function saveEdit() {
  try {
    await profilesApi.save(editName.value, editContent.value)
    ElMessage.success('已保存')
    editVisible.value = false
    load()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

async function del(row) {
  try {
    await ElMessageBox.confirm(`刪除檔案「${row.name}」？`, '確認', { type: 'warning' })
  } catch { return }
  await profilesApi.remove(row.name)
  ElMessage.success('已刪除')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div style="margin-bottom:14px">
      <el-button type="primary" :icon="'MagicStick'" @click="openGen">AI 生成檔案</el-button>
      <el-button :icon="'Refresh'" @click="load">刷新</el-button>
    </div>

    <el-alert type="info" :closable="false" style="margin-bottom:14px"
      title="種草檔案（Campaign Profile）決定推廣話術：診所菜單/賣點/@賬號/人設全在裡面。換診所只需用 AI 生成一份新檔案，種草項目選它即可。（養號是不帶推廣的水評，不需要檔案）" />

    <el-table :data="list" v-loading="loading" border>
      <el-table-column prop="name" label="文件名" width="200" />
      <el-table-column prop="title" label="標題" min-width="240" />
      <el-table-column label="大小" width="100"><template #default="{ row }">{{ row.size }} 字</template></el-table-column>
      <el-table-column label="操作" width="200">
        <template #default="{ row }">
          <el-button size="small" @click="openEdit(row)">查看 / 編輯</el-button>
          <el-button size="small" type="danger" @click="del(row)">刪除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- AI 生成 -->
    <el-dialog v-model="genVisible" title="AI 生成種草檔案" width="680px" top="5vh">
      <el-form :model="gen" label-width="110px">
        <el-form-item label="文件名" required>
          <el-input v-model="gen.name" placeholder="如 va_clinic（會存成 va_clinic.md）" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="診所名稱" required><el-input v-model="gen.clinic_name" placeholder="如 XX 醫美診所" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="推廣 @賬號" required><el-input v-model="gen.handle" placeholder="如 @your_clinic" /></el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="地點"><el-input v-model="gen.location" placeholder="城市 / 地區 / 地標，如 首爾江南站" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="品類"><el-input v-model="gen.category" placeholder="如 醫美 / 皮膚科 / 整形" /></el-form-item></el-col>
        </el-row>
        <el-form-item label="主打項目/菜單">
          <el-input v-model="gen.menu" type="textarea" :rows="3" placeholder="一行一項，如：音波拉提、皮秒、玻尿酸、肉毒、菲洛嘉水光…" />
        </el-form-item>
        <el-form-item label="賣點">
          <el-input v-model="gen.selling" type="textarea" :rows="3" placeholder="如：院長 1對1 不推銷、價格透明、有中文翻譯、效果自然、江南地鐵直達…" />
        </el-form-item>
        <el-form-item label="素人人設">
          <el-input v-model="gen.persona" type="textarea" :rows="2" placeholder="留空用默認：去過韓國醫美的台灣女生，真實顧客口吻" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="默認語言"><el-input v-model="gen.language" /></el-form-item></el-col>
        </el-row>
        <el-form-item label="補充信息">
          <el-input v-model="gen.extra" type="textarea" :rows="2" placeholder="其他想讓 AI 知道的（紅線、特色、優惠等），可留空" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="genVisible = false">取消</el-button>
        <el-button type="primary" :loading="generating" @click="doGenerate">
          {{ generating ? 'AI 生成中…' : '生成' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 查看 / 編輯 -->
    <el-dialog v-model="editVisible" :title="`檔案：${editTitle}`" width="760px" top="5vh">
      <el-input v-model="editContent" type="textarea" :rows="22" style="font-family:monospace" />
      <template #footer>
        <el-button @click="editVisible = false">關閉</el-button>
        <el-button type="primary" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
