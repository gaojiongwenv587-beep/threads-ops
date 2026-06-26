<script setup>
import { ref, onMounted } from 'vue'
import { accountsApi } from '../api/client'
import ProjectsManager from '../components/ProjectsManager.vue'

const accounts = ref([])

const defaultConfig = {
  accounts: [], scroll_rounds: 5, like_count: 5, comment_count: 1,
  do_like: true, do_comment: false, headless: true,
}

onMounted(async () => {
  try {
    const a = await accountsApi.list()
    accounts.value = (a.accounts || []).filter((x) => x.status === 'logged_in')
  } catch { /* ignore */ }
})
</script>

<template>
  <ProjectsManager type="nurture" :default-config="defaultConfig">
    <template #config="{ config }">
      <el-form-item label="賬號">
        <el-select v-model="config.accounts" multiple placeholder="選擇已登錄賬號" style="width:100%">
          <el-option v-for="a in accounts" :key="a.name" :label="`${a.name}（@${a.username}）`" :value="a.name" />
        </el-select>
      </el-form-item>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="滾動輪數"><el-input-number v-model="config.scroll_rounds" :min="1" :max="20" controls-position="right" style="width:100%" /></el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="點讚數量"><el-input-number v-model="config.like_count" :min="0" :max="20" controls-position="right" style="width:100%" /></el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="評論數量"><el-input-number v-model="config.comment_count" :min="0" :max="5" controls-position="right" style="width:100%" /></el-form-item>
        </el-col>
      </el-row>
      <el-form-item label="選項">
        <el-switch v-model="config.do_like" active-text="點讚" style="margin-right:18px" />
        <el-switch v-model="config.do_comment" active-text="評論（需憑證）" style="margin-right:18px" />
        <el-switch v-model="config.headless" active-text="後台無窗口" />
      </el-form-item>
    </template>
  </ProjectsManager>
</template>
