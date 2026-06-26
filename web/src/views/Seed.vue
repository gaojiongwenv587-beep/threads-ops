<script setup>
import { ref, onMounted } from 'vue'
import { accountsApi, seedApi } from '../api/client'
import ProjectsManager from '../components/ProjectsManager.vue'

const accounts = ref([])
const profiles = ref([])

const defaultConfig = {
  accounts: [], query: '', profile: '',
  limit: 15, search_type: 'recent',
  dry_run: true, cross_account_dedup: true, headless: true,
}

onMounted(async () => {
  try {
    const [a, p] = await Promise.all([accountsApi.list(), seedApi.profiles()])
    accounts.value = (a.accounts || []).filter((x) => x.status === 'logged_in')
    profiles.value = p.profiles || []
  } catch { /* ignore */ }
})
</script>

<template>
  <ProjectsManager type="seed" :default-config="defaultConfig">
    <template #config="{ config }">
      <el-form-item label="賬號">
        <el-select v-model="config.accounts" multiple placeholder="選擇已登錄賬號" style="width:100%">
          <el-option v-for="a in accounts" :key="a.name" :label="`${a.name}（@${a.username}）`" :value="a.name" />
        </el-select>
      </el-form-item>
      <el-form-item label="搜索詞"><el-input v-model="config.query" placeholder="如：韓國醫美 首爾" /></el-form-item>
      <el-form-item label="Profile">
        <el-select v-model="config.profile" placeholder="選擇 profile" clearable style="width:100%">
          <el-option v-for="p in profiles" :key="p" :label="p" :value="p" />
        </el-select>
      </el-form-item>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="搜索類型">
            <el-select v-model="config.search_type" style="width:100%">
              <el-option label="最新" value="recent" /><el-option label="熱門" value="all" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="每次抓取"><el-input-number v-model="config.limit" :min="5" :max="50" controls-position="right" style="width:100%" /></el-form-item>
        </el-col>
      </el-row>
      <el-form-item label="選項">
        <el-switch v-model="config.dry_run" active-text="預覽不發布" style="margin-right:18px" />
        <el-switch v-model="config.cross_account_dedup" active-text="跨號去重" style="margin-right:18px" />
        <el-switch v-model="config.headless" active-text="後台無窗口" />
      </el-form-item>
    </template>
  </ProjectsManager>
</template>
