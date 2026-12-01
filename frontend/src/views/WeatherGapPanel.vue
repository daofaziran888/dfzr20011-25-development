<template>
  <section class="gap-panel" data-testid="weather-gap-panel">
    <header class="gap-head">
      <div>
        <h3>{{ props.mode === 'dispatch' ? '补测交班：派发现场补测' : '河段天气缺报待办' }}</h3>
        <p class="gap-sub">
          <template v-if="props.mode === 'dispatch'">
            用补测交班单办理现场补测；领办后如有迟到读数，会提示是否仍需走一趟。
          </template>
          <template v-else>
            {{ readCheck?.read_ok ? '本时段读数已读取：可核对哪些河段确实缺报，再登记补测交班。' : '先读取本时段读数，读取失败的河段不能登记缺报。' }}
          </template>
        </p>
      </div>
      <div class="gap-head-actions">
        <label class="gap-window">
          <span>观测窗口</span>
          <input v-model="window" data-testid="gap-window" @change="reloadAll" />
        </label>
        <button class="btn" type="button" data-testid="gap-read" @click="reloadAll">重新读取</button>
        <button
          class="btn primary"
          type="button"
          data-testid="gap-toggle"
          @click="panelOpen = !panelOpen"
        >
          {{ panelOpen ? '收起缺报待办' : `查看缺报待办（${pending.count}）` }}
        </button>
      </div>
    </header>

    <p class="gap-read" data-testid="gap-read-status" :data-read-status="readCheck?.read_status_code ?? 'unknown'">
      <span :class="['badge', readCheck?.read_ok ? 'badge-ok' : 'badge-fail']">
        {{ readStatusLabel }}
      </span>
      <span>{{ statusMessage }}</span>
    </p>

    <template v-if="panelOpen">
      <div v-if="readCheck && !readCheck.read_ok" class="gap-blocked" data-testid="gap-read-failed">
        <strong>离线读取失败，无法确认缺报。</strong>
        <span>{{ readCheck.message }}；请恢复网络后重新读取，不能据此登记补测交班。</span>
        <ul v-if="readCheck.sections.length" class="gap-unknown">
          <li v-for="item in readCheck.sections" :key="item.河段">
            {{ item.河段 }}：读数未知（不是“无本时段读数”，不能登记补测）
          </li>
        </ul>
      </div>

      <div v-else-if="props.mode === 'weather'" class="gap-sections">
        <article
          v-for="item in readCheck?.sections ?? []"
          :key="item.河段"
          class="gap-card"
          :data-testid="`gap-row-${item.河段}`"
          :data-gap-status="item.gap_status"
        >
          <div class="gap-card-main">
            <strong>{{ item.河段 }}</strong>
            <span :class="['badge', item.has_reading ? 'badge-ok' : 'badge-gap']">
              {{ item.has_reading ? '已有读数' : '无本时段读数' }}
            </span>
          </div>
          <p class="gap-card-meta">
            本窗口气象记录 {{ item.reading_count }} 条<span v-if="item.latest_reading">，最近 {{ item.latest_reading.登记编号 }}</span>
          </p>
          <p v-if="item.active_handover" class="gap-card-handover">
            已有交班 {{ item.active_handover.登记编号 }}：{{ item.active_handover.status }}
            <span v-if="item.active_handover.待出巡确认" class="badge badge-warn">迟到读数已到，待确认是否仍出巡</span>
          </p>
          <div class="gap-card-actions">
            <button
              v-if="item.can_request_makeup"
              class="link"
              type="button"
              :data-testid="`gap-request-${item.河段}`"
              @click="openApply(item.河段)"
            >
              登记补测申请
            </button>
            <button
              v-if="item.active_handover"
              class="link"
              type="button"
              :data-testid="`gap-history-${item.active_handover.id}`"
              @click="openHistory(Number(item.active_handover.id))"
            >
              回看交班
            </button>
            <span v-if="!item.can_request_makeup && !item.active_handover" class="gap-note">
              读数齐全，无需补测
            </span>
          </div>
        </article>
        <p v-if="readCheck && !readCheck.sections.length" class="gap-empty">
          本时段没有可核对的河段，请先在巡护路线或气象观测中登记河段。
        </p>
      </div>

      <h4 class="gap-list-title">手机待办：等待出巡的补测交班</h4>
      <ul v-if="pending.items.length" class="gap-pending" data-testid="gap-pending-list">
        <li
          v-for="item in pending.items"
          :key="item.id"
          class="gap-pending-row"
          :data-testid="`pending-makeup-${item.id}`"
          :data-status="String(item.status)"
        >
          <div class="gap-pending-main">
            <strong>{{ item.河段 }}</strong>
            <span>{{ item.观测窗口 }}</span>
            <span class="badge" :class="item.status === '已领办' ? 'badge-warn' : 'badge-gap'">{{ item.status }}</span>
            <span v-if="item.待出巡确认" class="badge badge-warn">待现场确认</span>
          </div>
          <p class="gap-pending-meta">
            {{ item.缺报原因 }}
            <template v-if="item.迟到读数">；迟到读数 {{ item.迟到读数 }}（{{ item.迟到报送人 || '未署名' }}）</template>
            <template v-if="item.派发任务单号">；已派发 {{ item.派发任务单号 }}</template>
          </p>
          <p v-if="item.出巡结论" class="gap-pending-outcome">{{ item.出巡结论 }}</p>
          <div class="gap-card-actions">
            <button
              v-if="item.status === '待确认'"
              class="link"
              type="button"
              :data-testid="`confirm-${item.id}`"
              @click="act(Number(item.id), '确认交班')"
            >
              确认交班
            </button>
            <button
              v-if="item.status === '待领办'"
              class="link"
              type="button"
              :data-testid="`claim-${item.id}`"
              @click="act(Number(item.id), '领办')"
            >
              领办
            </button>
            <button
              v-if="item.status === '待领办' || item.status === '待确认'"
              class="link"
              type="button"
              :data-testid="`dispatch-${item.id}`"
              @click="openDispatch(Number(item.id))"
            >
              派发补测
            </button>
            <button
              v-if="item.status === '已领办'"
              class="link"
              type="button"
              :data-testid="`complete-${item.id}`"
              @click="act(Number(item.id), '完成补测')"
            >
              完成补测
            </button>
            <button
              v-if="item.status === '已领办' && item.迟到读数"
              class="link"
              type="button"
              :data-testid="`no-visit-${item.id}`"
              @click="act(Number(item.id), '确认无需出巡')"
            >
              确认无需出巡
            </button>
            <button
              class="link"
              type="button"
              :data-testid="`history-${item.id}`"
              @click="openHistory(Number(item.id))"
            >
              回看
            </button>
          </div>
        </li>
      </ul>
      <p v-else class="gap-empty" data-testid="gap-pending-empty">暂无待领的补测交班。</p>
    </template>

    <p v-if="errorMessage" class="error-text" data-testid="gap-error">{{ errorMessage }}</p>
    <p v-if="noticeMessage" class="gap-notice" data-testid="gap-notice">{{ noticeMessage }}</p>

    <div v-if="applySection" class="modal-backdrop" data-testid="makeup-apply-modal">
      <form class="modal" @submit.prevent="submitApply">
        <h3>登记补测交班单</h3>
        <p class="gap-modal-hint">
          已成功读取 {{ window }} 读数，{{ applySection }} 本时段无记录。读取失败时不允许登记。
        </p>
        <label class="create-field">
          <span>河段</span>
          <input v-model="applyForm.河段" data-testid="makeup-section" required />
        </label>
        <label class="create-field">
          <span>观测窗口</span>
          <input v-model="applyForm.观测窗口" data-testid="makeup-window" required />
        </label>
        <label class="create-field">
          <span>缺报原因</span>
          <input v-model="applyForm.缺报原因" data-testid="makeup-reason" />
        </label>
        <label class="create-field">
          <span>申请人</span>
          <input v-model="applyForm.申请人" data-testid="makeup-applicant" />
        </label>
        <label class="create-field">
          <span>负责人</span>
          <input v-model="applyForm.负责人" data-testid="makeup-owner" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="applySection = ''">取消</button>
          <button class="btn primary" type="submit" data-testid="makeup-submit" :disabled="busy">
            {{ busy ? '提交中…' : '提交补测申请' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="dispatchTarget" class="modal-backdrop" data-testid="makeup-dispatch-modal">
      <form class="modal" @submit.prevent="submitDispatch">
        <h3>用补测交班单派发现场补测</h3>
        <p class="gap-modal-hint">生成任务派发单后，交班单自动转为已领办。</p>
        <label class="create-field">
          <span>指派人员</span>
          <input v-model="dispatchForm.assignee" data-testid="dispatch-assignee" />
        </label>
        <label class="create-field">
          <span>派发人</span>
          <input v-model="dispatchForm.operator" data-testid="dispatch-operator" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="dispatchTarget = 0">取消</button>
          <button class="btn primary" type="submit" data-testid="dispatch-submit" :disabled="busy">
            {{ busy ? '派发中…' : '派发补测任务' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="history" class="modal-backdrop" data-testid="makeup-history-modal">
      <div class="modal">
        <h3>补测交班回看：{{ history.handover.登记编号 }}</h3>
        <dl class="gap-history">
          <dt>河段 / 窗口</dt>
          <dd>{{ history.handover.河段 }} · {{ history.handover.观测窗口 }}</dd>
          <dt>当时为什么缺报</dt>
          <dd data-testid="history-reason">{{ history.reason }}</dd>
          <dt>核对依据</dt>
          <dd>{{ history.read_check.核对依据 || '—' }}（{{ history.read_check.核对时间 || '—' }}）</dd>
          <dt>当前状态</dt>
          <dd>{{ history.handover.status }} · {{ history.outcome || '—' }}</dd>
          <dt>原补测是否还得走一趟</dt>
          <dd data-testid="history-still-needs-visit">
            {{ history.still_needs_visit ? '仍需出巡（已领办，待现场确认）' : '无需再出巡' }}
          </dd>
          <dt>迟到读数</dt>
          <dd data-testid="history-late-readings">
            <template v-if="history.late_readings.length">
              <span v-for="reading in history.late_readings" :key="reading.id" class="gap-late-reading">
                实际报送人：{{ reading.实际报送人 || '未署名' }}，
                {{ reading.登记编号 }}（{{ reading.观测时间 }}）
              </span>
            </template>
            <template v-else>尚未收到迟到读数</template>
          </dd>
          <dt>派发任务单</dt>
          <dd>
            <template v-if="history.dispatches.length">
              <span v-for="task in history.dispatches" :key="task.id">
                {{ task.登记编号 }} · {{ task.指派人员 }} · {{ task.执行时段 }}
              </span>
            </template>
            <template v-else>尚未派发</template>
          </dd>
        </dl>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="history-close" @click="history = null">关闭</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { createEntry, runAction } from '@/api/backend-service'
import {
  currentWindow,
  dispatchMakeup,
  fetchMakeupHistory,
  fetchPendingMakeups,
  fetchReadCheck,
} from '@/api/weather-makeup'
import type { MakeupHistory, PendingMakeup, ReadCheck } from '@/api/weather-makeup'
import { isOnline } from '@/utils/offline-queue'

const props = withDefaults(defineProps<{ mode?: 'weather' | 'dispatch' }>(), {
  mode: 'weather',
})
const panelOpen = ref(true)
const emit = defineEmits<{
  changed: []
  gaps: [payload: { readOk: boolean; sections: string[]; pendingCount: number }]
}>()
const window = ref(currentWindow())
const readCheck = ref<ReadCheck | null>(null)
const pending = ref<PendingMakeup>({
  count: 0, 待领办: 0, 待确认: 0, 已领办: 0, 待现场确认: 0, items: [],
})
const errorMessage = ref('')
const noticeMessage = ref('')
const busy = ref(false)

const applySection = ref('')
const applyForm = ref({ 河段: '', 观测窗口: '', 缺报原因: '', 申请人: '', 负责人: '' })
const dispatchTarget = ref(0)
const dispatchForm = ref({ assignee: '', operator: '' })
const history = ref<MakeupHistory | null>(null)

const readStatusLabel = computed(() => {
  if (!readCheck.value) return '尚未读取'
  return readCheck.value.read_ok ? '已读取' : '离线读取失败'
})
const statusMessage = computed(() => {
  if (!readCheck.value) return '正在读取本时段读数…'
  if (!readCheck.value.read_ok) {
    return readCheck.value.message
  }
  return readCheck.value.message
})

async function reloadAll() {
  errorMessage.value = ''
  noticeMessage.value = ''
  const targetWindow = window.value.trim() || currentWindow()
  window.value = targetWindow
  readCheck.value = null
  if (!isOnline()) {
    readCheck.value = {
      window: targetWindow,
      read_status: '读取失败',
      read_status_code: 'read_failed',
      read_ok: false,
      reason: 'read_failed',
      message: '离线读取失败，无法确认各河段是否缺报，不能据此登记补测交班',
      checked_at: '',
      sections: [],
      gaps: [],
      pending_count: pending.value.count,
      confirmed_gap_count: 0,
    }
  } else {
    try {
      readCheck.value = await fetchReadCheck(targetWindow)
    } catch {
      // 网络失败同样是“读取失败”，不能降级成“无读数”。
      readCheck.value = {
        window: targetWindow,
        read_status: '读取失败',
        read_status_code: 'read_failed',
        read_ok: false,
        reason: 'read_failed',
        message: '离线读取失败，无法确认各河段是否缺报，不能据此登记补测交班',
        checked_at: '',
        sections: [],
        gaps: [],
        pending_count: pending.value.count,
        confirmed_gap_count: 0,
      }
    }
  }
  await reloadPending()
  emit('gaps', {
    readOk: readCheck.value?.read_ok ?? false,
    sections: (readCheck.value?.gaps ?? []).map((item) => item.河段),
    pendingCount: pending.value.count,
  })
}

async function reloadPending() {
  try {
    pending.value = await fetchPendingMakeups()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补测待办读取失败'
  }
}

function openApply(section: string) {
  applySection.value = section
  applyForm.value = {
    河段: section,
    观测窗口: window.value,
    缺报原因: `${window.value} 未收到${section}气象观测读数`,
    申请人: '',
    负责人: '',
  }
  errorMessage.value = ''
}

async function submitApply() {
  busy.value = true
  errorMessage.value = ''
  try {
    // 只有成功读取且本窗口确实无记录时才能提交；读取失败一律拦在前端。
    if (!readCheck.value?.read_ok) {
      throw new Error('读数读取失败，无法确认缺报，不能登记补测交班')
    }
    const section = readCheck.value.sections.find((item) => item.河段 === applyForm.value.河段)
    if (!section || !section.confirmed_missing) {
      throw new Error(`${applyForm.value.河段} 已有本时段读数，不属于缺报`)
    }
    const result = await createEntry('weather_makeup', {
      ...applyForm.value,
      读数核对: '已读取且无记录',
      核对来源: '气象观测',
    })
    if (!result.ok) throw new Error(result.message)
    applySection.value = ''
    noticeMessage.value = `补测交班单已登记，等待确认后进入手机待办`
    await reloadAll()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补测申请登记失败'
  } finally {
    busy.value = false
  }
}

function openDispatch(id: number) {
  dispatchTarget.value = id
  dispatchForm.value = { assignee: '', operator: '' }
  errorMessage.value = ''
}

async function submitDispatch() {
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await dispatchMakeup(dispatchTarget.value, { ...dispatchForm.value })
    if (!result.ok) throw new Error(result.message)
    dispatchTarget.value = 0
    noticeMessage.value = result.message
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补测派发失败'
  } finally {
    busy.value = false
  }
}

async function act(id: number, action: string) {
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await runAction('weather_makeup', id, action)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reloadAll()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    busy.value = false
  }
}

async function openHistory(id: number) {
  errorMessage.value = ''
  try {
    history.value = await fetchMakeupHistory(id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交班回看读取失败'
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.gap-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  margin: 12px 0;
}
.gap-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.gap-head h3 { margin: 0 0 4px; font-size: 16px; }
.gap-sub { margin: 0; color: var(--muted); font-size: 12px; }
.gap-head-actions { display: flex; gap: 8px; align-items: flex-end; flex-wrap: wrap; }
.gap-window { display: flex; flex-direction: column; font-size: 12px; color: var(--muted); gap: 4px; }
.gap-window input {
  font: inherit;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 7px 8px;
}
.gap-read { display: flex; align-items: center; gap: 8px; font-size: 13px; margin: 12px 0; }
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 12px;
  font-weight: 600;
  background: #e6ede7;
  color: #344e40;
}
.badge-ok { background: #dcefdc; color: #1d5a2d; }
.badge-gap { background: #fde8c8; color: #7a4a04; }
.badge-fail { background: #fbdada; color: #8c1d1d; }
.badge-warn { background: #fde8c8; color: #7a4a04; }
.gap-blocked {
  display: flex;
  flex-direction: column;
  gap: 4px;
  border: 1px dashed #c98b8b;
  background: #fdf3f3;
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 13px;
  color: #7a2222;
}
.gap-sections { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; }
.gap-unknown { margin: 4px 0 0; padding-left: 18px; font-size: 12px; }
.gap-card { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
.gap-card-main { display: flex; align-items: center; gap: 8px; }
.gap-card-meta, .gap-card-handover { font-size: 12px; color: var(--muted); margin: 6px 0 0; }
.gap-card-actions { display: flex; gap: 10px; align-items: center; margin-top: 8px; flex-wrap: wrap; }
.gap-note, .gap-empty { font-size: 12px; color: var(--muted); }
.gap-list-title { margin: 16px 0 8px; font-size: 14px; }
.gap-pending { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 8px; }
.gap-pending-row { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
.gap-pending-main { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.gap-pending-meta { font-size: 12px; color: var(--muted); margin: 6px 0 0; }
.gap-pending-outcome { font-size: 12px; margin: 6px 0 0; }
.gap-notice { color: #1d5a2d; font-size: 12px; }
.gap-modal-hint { color: var(--muted); font-size: 12px; }
.gap-history { display: grid; grid-template-columns: 150px 1fr; gap: 6px 12px; font-size: 13px; }
.gap-history dt { color: var(--muted); }
.gap-history dd { margin: 0; }
.gap-late-reading { display: block; }
@media (max-width: 720px) {
  .gap-sections { grid-template-columns: 1fr; }
  .gap-history { grid-template-columns: 1fr; }
  .gap-history dt { margin-top: 8px; }
}
</style>
