<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const activeMenu = computed(() => route.path)

const menus = [
  { index: '/dashboard', title: '儀表板', icon: 'Odometer' },
  { index: '/seed', title: '種草流水線', icon: 'MagicStick' },
  { index: '/profiles', title: '種草檔案', icon: 'Document' },
  { index: '/nurture', title: '養號管理', icon: 'Refresh' },
  { index: '/monitor', title: '監控', icon: 'Bell' },
  { index: '/comment-report', title: '評論分析', icon: 'DataAnalysis' },
  { index: '/settings', title: '設定', icon: 'Setting' },
  { index: '/logs', title: '日誌', icon: 'Document' },
]
</script>

<template>
  <el-container class="layout">
    <el-aside width="200px" class="aside">
      <div class="logo">Threads 運營</div>
      <el-menu :default-active="activeMenu" router class="menu">
        <el-menu-item v-for="m in menus" :key="m.index" :index="m.index">
          <el-icon><component :is="m.icon" /></el-icon>
          <span>{{ m.title }}</span>
        </el-menu-item>
      </el-menu>
    </el-aside>
    <el-container>
      <el-header class="header">{{ route.meta.title || '' }}</el-header>
      <el-main>
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<style>
html, body, #app { height: 100%; margin: 0; }
.layout { height: 100vh; }
.aside { background: #1f2329; color: #fff; }
.logo { height: 60px; line-height: 60px; text-align: center; font-size: 18px; font-weight: 600; color: #fff; }
.menu { border-right: none; background: #1f2329; }
.menu .el-menu-item { color: #c0c4cc; }
.menu .el-menu-item.is-active { color: #fff; background: #2b303a; }
.header { display: flex; align-items: center; font-size: 16px; font-weight: 600; border-bottom: 1px solid #ebeef5; background: #fff; }
</style>
