<script setup>
import { computed } from 'vue'

const props = defineProps({
  modelValue: { type: Object, required: true },   // {windows:[{days,start,end}], daily_count, jitter_min}
  dailyLabel: { type: String, default: '每日數量' },
  dailyUnit: { type: String, default: '次' },
})
const emit = defineEmits(['update:modelValue'])

const WEEKDAYS = [
  { v: 0, l: '一' }, { v: 1, l: '二' }, { v: 2, l: '三' }, { v: 3, l: '四' },
  { v: 4, l: '五' }, { v: 5, l: '六' }, { v: 6, l: '日' },
]

const sched = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

function patch(p) {
  emit('update:modelValue', { ...props.modelValue, ...p })
}
function addWindow() {
  const windows = [...(props.modelValue.windows || []), { days: [0, 1, 2, 3, 4], start: '14:00', end: '17:30' }]
  patch({ windows })
}
function removeWindow(i) {
  const windows = [...(props.modelValue.windows || [])]
  windows.splice(i, 1)
  patch({ windows })
}
function setWin(i, key, val) {
  const windows = props.modelValue.windows.map((w, idx) => (idx === i ? { ...w, [key]: val } : w))
  patch({ windows })
}
</script>

<template>
  <div class="sched">
    <div class="row">
      <span class="lab">活躍時段</span>
      <el-button size="small" :icon="'Plus'" @click="addWindow">加時段</el-button>
    </div>
    <div v-for="(w, i) in sched.windows || []" :key="i" class="win">
      <el-checkbox-group :model-value="w.days" @update:model-value="(v) => setWin(i, 'days', v)" size="small">
        <el-checkbox-button v-for="d in WEEKDAYS" :key="d.v" :value="d.v">{{ d.l }}</el-checkbox-button>
      </el-checkbox-group>
      <el-time-picker :model-value="w.start" @update:model-value="(v) => setWin(i, 'start', v)"
        format="HH:mm" value-format="HH:mm" placeholder="開始" size="small" style="width:110px" />
      <span>—</span>
      <el-time-picker :model-value="w.end" @update:model-value="(v) => setWin(i, 'end', v)"
        format="HH:mm" value-format="HH:mm" placeholder="結束" size="small" style="width:110px" />
      <el-button size="small" type="danger" :icon="'Delete'" circle @click="removeWindow(i)" />
    </div>
    <div v-if="!(sched.windows && sched.windows.length)" class="hint">未設時段 = 任意時間都可運行</div>

    <div class="row" style="margin-top:10px">
      <span class="lab">{{ dailyLabel }}</span>
      <el-input-number :model-value="sched.daily_count" @update:model-value="(v) => patch({ daily_count: v })"
        :min="1" :max="50" controls-position="right" size="small" style="width:130px" />
      <span class="unit">{{ dailyUnit }} / 天（系統自動分散到活躍時段，像真人）</span>
    </div>
    <div class="row">
      <span class="lab">時間抖動</span>
      <el-input-number :model-value="sched.jitter_min" @update:model-value="(v) => patch({ jitter_min: v })"
        :min="0" :max="60" :step="5" controls-position="right" size="small" style="width:130px" />
      <span class="unit">分鐘（每個時刻 ± 隨機，避免機械規律）</span>
    </div>
  </div>
</template>

<style scoped>
.sched { background: #fafafa; border: 1px solid #ebeef5; border-radius: 6px; padding: 12px; }
.row { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.win { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
.lab { width: 72px; color: #606266; font-size: 13px; }
.unit { color: #909399; font-size: 12px; }
.hint { color: #909399; font-size: 12px; margin: 4px 0; }
</style>
