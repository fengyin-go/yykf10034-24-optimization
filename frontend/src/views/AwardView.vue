<template>
  <section class="award-page" data-testid="award-page">
    <header class="page-head">
      <div>
        <h2>赛事收尾颁奖</h2>
        <p class="page-desc">
          赛事经理多选同届已确认奖项一次提交闭幕制证；重开批次时逐条核对更正件、既成印件和待办理件，
          再从颁奖处理回执确认哪些奖项可以登记颁发。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="refresh-award" @click="reloadAll">刷新</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="award-error">{{ errorMessage }}</p>
    <p v-if="okMessage" class="ok-text" data-testid="award-ok">{{ okMessage }}</p>

    <!-- ① 选届与多选奖项 -->
    <section class="award-panel">
      <h3>① 选择本届已确认奖项，一次提交制证</h3>
      <div class="award-toolbar">
        <label class="filter-item">
          <span>关联赛事</span>
          <select v-model="selectedEvent" data-testid="award-event" @change="loadRankings">
            <option value="">请选择赛事</option>
            <option v-for="event in events" :key="event.id" :value="event.赛事名称">
              {{ event.赛事名称 }}（{{ event.status }}）
            </option>
          </select>
        </label>
        <button
          class="btn primary"
          type="button"
          data-testid="submit-batch"
          :disabled="!selectedEvent || selectedRankings.length === 0 || submitting"
          @click="submitBatch"
        >
          {{ submitting ? '提交中…' : `提交 ${selectedRankings.length} 份奖项制证` }}
        </button>
      </div>

      <table class="data-table">
        <thead>
          <tr>
            <th>选择</th>
            <th>队伍名称</th>
            <th>排名</th>
            <th>总积分</th>
            <th>当前状态</th>
            <th>说明</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="ranking in rankings" :key="ranking.id" :data-testid="`ranking-${ranking.id}`">
            <td>
              <input
                v-model="selectedRankings"
                type="checkbox"
                :value="ranking.id"
                :disabled="ranking.status !== '已确认'"
                :data-testid="`ranking-pick-${ranking.id}`"
              />
            </td>
            <td>{{ ranking.队伍名称 }}</td>
            <td>{{ ranking.排名 }}</td>
            <td>{{ ranking.总积分 }}</td>
            <td>{{ ranking.status }}</td>
            <td>{{ ranking.status === '已确认' ? '可进入制证批次' : '只处理已确认排名，不可选' }}</td>
          </tr>
          <tr v-if="!rankings.length">
            <td colspan="6" class="empty-state">请选择赛事后查看已确认排名</td>
          </tr>
        </tbody>
      </table>
      <p v-if="crossEventHint" class="hint-text">{{ crossEventHint }}</p>
    </section>

    <!-- ② 批次列表 -->
    <section class="award-panel">
      <h3>② 颁奖批次与续办</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>批次</th>
            <th>关联赛事</th>
            <th>状态</th>
            <th>回次</th>
            <th>奖项</th>
            <th>已交付</th>
            <th>待复核</th>
            <th>未办理</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="batch in batches" :key="batch.id" :data-testid="`batch-${batch.id}`">
            <td>#{{ batch.id }}</td>
            <td>{{ batch.关联赛事 }}</td>
            <td>{{ batch.status }}</td>
            <td>第 {{ batch.回次 }} 回次</td>
            <td>{{ batch.奖项数 }}</td>
            <td>{{ batch.已交付 }}</td>
            <td>{{ batch.待复核 }}</td>
            <td>{{ batch.未办理 }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`open-batch-${batch.id}`" @click="openBatch(batch.id)">
                重开核对
              </button>
              <button class="link" type="button" :data-testid="`process-batch-${batch.id}`" @click="continueBatch(batch.id)">
                续办
              </button>
            </td>
          </tr>
          <tr v-if="!batches.length">
            <td colspan="9" class="empty-state">还没有颁奖批次</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- ③ 重开批次：逐条区分更正件 / 既成印件 -->
    <section v-if="detail" class="award-panel" data-testid="batch-detail">
      <h3>③ 重开批次 #{{ detail.batch.id }}：{{ detail.batch.关联赛事 }}</h3>
      <p class="hint-text">
        状态：{{ detail.batch.status }} · 第 {{ detail.batch.回次 }} 回次 ·
        更正 {{ detail.重开核对.更正?.length || 0 }} 条 ·
        既成印件 {{ detail.重开核对.既成印件?.length || 0 }} 条 ·
        待办理 {{ detail.重开核对.待办理?.length || 0 }} 条
      </p>

      <table class="data-table">
        <thead>
          <tr>
            <th>奖项</th>
            <th>队伍</th>
            <th>名次</th>
            <th>排名快照</th>
            <th>印件状态</th>
            <th>变更类型</th>
            <th>工单</th>
            <th>当前有效</th>
            <th>登记颁发</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in detail.items"
            :key="item.id"
            :data-testid="`item-${item.id}`"
            :data-current="String(item.当前有效)"
          >
            <td>{{ item.奖项名称 }}</td>
            <td>{{ item.队伍名称 }}</td>
            <td>{{ item.名次 }}</td>
            <td class="snapshot">{{ item.排名快照 }}</td>
            <td>{{ item.status }}</td>
            <td>{{ item.变更类型 }}</td>
            <td>
              <span v-if="item.印件工单">
                #{{ item.印件工单.id }} {{ item.印件工单.status }}
                <span v-if="item.印件工单.复用自工单">（复用自 #{{ item.印件工单.复用自工单 }}）</span>
              </span>
              <span v-else>—</span>
            </td>
            <td>{{ item.当前有效 ? '是' : '否（旧件）' }}</td>
            <td>
              <button
                class="link"
                type="button"
                :data-testid="`issue-${item.id}`"
                :disabled="!item.可登记颁发"
                @click="issue(item)"
              >
                登记颁发
              </button>
              <button
                v-if="item.当前有效 && ['办理失败', '待复核', '待办理'].includes(item.status)"
                class="link"
                type="button"
                :data-testid="`retry-${item.id}`"
                @click="retryItem(item)"
              >
                重试
              </button>
            </td>
          </tr>
        </tbody>
      </table>

      <div class="award-toolbar">
        <label class="filter-item">
          <span>更正为（本届已确认排名）</span>
          <select v-model="correctTarget" data-testid="correct-target">
            <option :value="0">请选择新排名</option>
            <option
              v-for="ranking in confirmedRankings"
              :key="ranking.id"
              :value="ranking.id"
            >
              {{ ranking.队伍名称 }}（第{{ ranking.排名 }}名 / {{ ranking.总积分 }}分）
            </option>
          </select>
        </label>
        <label class="filter-item">
          <span>更正旧奖项</span>
          <select v-model="correctItemId" data-testid="correct-item">
            <option :value="0">默认本届当前冠军</option>
            <option v-for="item in currentItems" :key="item.id" :value="item.id">
              {{ item.队伍名称 }} · {{ item.奖项名称 }}
            </option>
          </select>
        </label>
        <button
          class="btn"
          type="button"
          data-testid="submit-correct"
          :disabled="!correctTarget"
          @click="correct"
        >
          提交更正
        </button>
      </div>

      <h4>颁奖处理回执（逐条列出已交付 / 待复核 / 未办理）</h4>
      <p class="hint-text">
        已交付 {{ detail.receipt?.已交付 ?? 0 }} ·
        待复核 {{ detail.receipt?.待复核 ?? 0 }} ·
        未办理 {{ detail.receipt?.未办理 ?? 0 }}
        <span v-if="detail.receipt">（第 {{ detail.receipt.回次 }} 回次，{{ detail.receipt.生成时间 }}）</span>
      </p>
      <table class="data-table" data-testid="receipt-table">
        <thead>
          <tr>
            <th>队伍</th>
            <th>排名快照</th>
            <th>回执状态</th>
            <th>变更类型</th>
            <th>处理回次</th>
            <th>工单</th>
            <th>当前可登记颁发</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="line in detail.receipt?.items || []" :key="line.奖项id">
            <td>{{ line.队伍名称 }}</td>
            <td class="snapshot">{{ line.排名快照 }}</td>
            <td>{{ line.状态 }}</td>
            <td>{{ line.变更类型 }}</td>
            <td>{{ line.处理回次 }}</td>
            <td>{{ line.印件工单id ? `#${line.印件工单id} ${line.工单状态}` : '—' }}</td>
            <td>{{ line.可登记颁发 ? '可登记颁发' : '不可' }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- ④ 印房工单 -->
    <section class="award-panel">
      <h3>④ 印房工单</h3>
      <table class="data-table" data-testid="order-table">
        <thead>
          <tr>
            <th>工单</th>
            <th>赛事</th>
            <th>队伍</th>
            <th>状态</th>
            <th>是否还需出印</th>
            <th>可复用</th>
            <th>复用去向</th>
            <th>废件</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="order in orders" :key="order.id" :data-testid="`order-${order.id}`">
            <td>#{{ order.id }}<span v-if="order.复用自工单">（复用自 #{{ order.复用自工单 }}）</span></td>
            <td>{{ order.关联赛事 }}</td>
            <td>{{ order.当前队伍名称 }}</td>
            <td>{{ order.status }}</td>
            <td>{{ order.是否还需出印 ? '需出印' : '无需出印' }}</td>
            <td>{{ order.可复用 ? '可复用' : '—' }}</td>
            <td>{{ order.复用去向 ? `#${order.复用去向}` : '—' }}</td>
            <td>
              <span v-if="order.废件.数量 > 0">
                {{ order.废件.数量 }} 份 · {{ order.废件.交回状态 }}
              </span>
              <span v-else>—</span>
            </td>
            <td class="row-actions">
              <button
                class="link"
                type="button"
                :data-testid="`stop-order-${order.id}`"
                :disabled="!['待开印', '已开印'].includes(order.status)"
                @click="stopOrder(order)"
              >
                停印
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`complete-order-${order.id}`"
                :disabled="!['待开印', '已开印'].includes(order.status)"
                @click="completeOrder(order)"
              >
                完成出印
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`return-waste-${order.id}`"
                :disabled="order.废件.数量 === 0 || order.废件.交回状态 === '已交回'"
                @click="returnWaste(order)"
              >
                交回废件
              </button>
            </td>
          </tr>
          <tr v-if="!orders.length">
            <td colspan="9" class="empty-state">还没有开印工单</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- ⑤ 颁发窗口 -->
    <section class="award-panel">
      <h3>⑤ 颁发窗口：只认一份当前冠军证</h3>
      <p class="hint-text">
        当前冠军证：
        <strong data-testid="current-champion">
          {{ pending.champion ? `${pending.champion.队伍名称}（奖项 #${pending.champion.id}）` : '暂无' }}
        </strong>
        · 可登记颁发 {{ pending.summary.可登记颁发 }} 份
      </p>
      <table class="data-table" data-testid="issue-table">
        <thead>
          <tr>
            <th>队伍</th>
            <th>奖项</th>
            <th>排名快照</th>
            <th>当前冠军证</th>
            <th>可登记颁发</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in pending.items" :key="item.id" :data-testid="`pending-${item.id}`">
            <td>{{ item.队伍名称 }}</td>
            <td>{{ item.奖项名称 }} / {{ item.证书类型 }}</td>
            <td class="snapshot">{{ item.排名快照 }}</td>
            <td>{{ item.当前冠军证 ? '是' : '否' }}</td>
            <td>{{ item.可登记颁发 ? '可登记颁发' : '不可' }}</td>
            <td>
              <button
                class="link"
                type="button"
                :data-testid="`window-issue-${item.id}`"
                :disabled="!item.可登记颁发"
                @click="issue(item)"
              >
                登记颁发
              </button>
            </td>
          </tr>
          <tr v-if="!pending.items.length">
            <td colspan="6" class="empty-state">当前没有可登记的已交付印件</td>
          </tr>
        </tbody>
      </table>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  completeOrder as completePrintOrder,
  correctAward,
  getBatch,
  issueItem,
  listAwardEvents,
  listBatches,
  listEventRankings,
  listOrders,
  listPendingIssues,
  processBatch,
  returnWaste as returnPrintWaste,
  stopOrder as stopPrintOrder,
  submitBatch as submitAwardBatch,
  type AwardBatch,
  type AwardBatchDetail,
  type AwardEvent,
  type AwardItem,
  type AwardRanking,
  type PrintOrder,
} from '@/api/award-service'

const errorMessage = ref('')
const okMessage = ref('')
const events = ref<AwardEvent[]>([])
const selectedEvent = ref('')
const rankings = ref<AwardRanking[]>([])
const selectedRankings = ref<number[]>([])
const batches = ref<AwardBatch[]>([])
const detail = ref<AwardBatchDetail | null>(null)
const orders = ref<PrintOrder[]>([])
const pending = ref<{
  items: AwardItem[]
  champion: AwardItem | null
  summary: { 可登记颁发: number; 当前冠军证: number | null }
}>({ items: [], champion: null, summary: { 可登记颁发: 0, 当前冠军证: null } })
const submitting = ref(false)
const correctTarget = ref(0)
const correctItemId = ref(0)

const confirmedRankings = computed(() =>
  rankings.value.filter((ranking) => ranking.status === '已确认'),
)
const currentItems = computed(() =>
  (detail.value?.items || []).filter((item) => item.当前有效),
)
const crossEventHint = computed(() => {
  const eventsInSelection = new Set(
    rankings.value
      .filter((ranking) => selectedRankings.value.includes(ranking.id))
      .map((ranking) => ranking.关联赛事),
  )
  return eventsInSelection.size > 1 ? '所选奖项跨多届赛事，提交会被拦下' : ''
})

function remember(message: string) {
  okMessage.value = message
}

function fail(error: unknown) {
  errorMessage.value = error instanceof Error ? error.message : '操作失败'
}

async function reloadAll() {
  errorMessage.value = ''
  try {
    batches.value = (await listBatches(selectedEvent.value || undefined)).items
    orders.value = (await listOrders(selectedEvent.value || undefined)).items
    pending.value = await listPendingIssues(selectedEvent.value || undefined)
    if (detail.value) await openBatch(detail.value.batch.id, false)
  } catch (error) {
    fail(error)
  }
}

async function loadRankings() {
  selectedRankings.value = []
  errorMessage.value = ''
  if (!selectedEvent.value) {
    rankings.value = []
    return
  }
  try {
    rankings.value = (await listEventRankings(selectedEvent.value)).items
    await reloadAll()
  } catch (error) {
    fail(error)
  }
}

async function submitBatch() {
  submitting.value = true
  errorMessage.value = ''
  try {
    const result = await submitAwardBatch(selectedEvent.value, selectedRankings.value)
    if (!result.ok) throw new Error(result.message)
    remember(result.message)
    selectedRankings.value = []
    await reloadAll()
    await openBatch(result.entry?.batch?.id)
  } catch (error) {
    fail(error)
  } finally {
    submitting.value = false
  }
}

async function openBatch(batchId?: number, clearMessage = true) {
  if (!batchId) return
  if (clearMessage) {
    errorMessage.value = ''
    okMessage.value = ''
  }
  detail.value = await getBatch(batchId)
  correctTarget.value = 0
  correctItemId.value = 0
}

async function continueBatch(batchId: number) {
  errorMessage.value = ''
  try {
    const result = await processBatch(batchId)
    if (!result.ok) throw new Error(result.message)
    remember(result.message)
    await openBatch(batchId, false)
    await reloadAll()
  } catch (error) {
    fail(error)
  }
}

async function correct() {
  if (!detail.value) return
  errorMessage.value = ''
  try {
    const result = await correctAward(detail.value.batch.id, {
      item_id: correctItemId.value || undefined,
      new_ranking_id: correctTarget.value,
    })
    if (!result.ok) throw new Error(result.message)
    remember(result.message)
    await openBatch(detail.value.batch.id, false)
    await reloadAll()
  } catch (error) {
    fail(error)
  }
}

async function issue(item: AwardItem) {
  errorMessage.value = ''
  try {
    const result = await issueItem(item.id)
    if (!result.ok) throw new Error(result.message)
    remember(result.message)
    await reloadAll()
  } catch (error) {
    fail(error)
  }
}

async function stopOrder(order: PrintOrder) {
  errorMessage.value = ''
  try {
    const result = await stopPrintOrder(order.id, '赛事经理在印房停印')
    if (!result.ok) throw new Error(result.message)
    remember(result.message)
    await reloadAll()
  } catch (error) {
    fail(error)
  }
}

async function completeOrder(order: PrintOrder) {
  errorMessage.value = ''
  try {
    const result = await completePrintOrder(order.id)
    if (!result.ok) throw new Error(result.message)
    remember(result.message)
    await reloadAll()
  } catch (error) {
    fail(error)
  }
}

async function returnWaste(order: PrintOrder) {
  errorMessage.value = ''
  try {
    const result = await returnPrintWaste(order.id)
    if (!result.ok) throw new Error(result.message)
    remember(result.message)
    await reloadAll()
  } catch (error) {
    fail(error)
  }
}

// 未交付件的重试入口：对单条印件调用续办即可，失败件会从新工单继续。
async function retryItem(item: AwardItem) {
  errorMessage.value = ''
  try {
    const result = await processBatch(item.批次id, [item.id])
    if (!result.ok) throw new Error(result.message)
    remember(result.message)
    await reloadAll()
  } catch (error) {
    fail(error)
  }
}

onMounted(async () => {
  try {
    events.value = (await listAwardEvents()).items
  } catch (error) {
    fail(error)
  }
  await reloadAll()
})
</script>

<style scoped>
.award-page { display: flex; flex-direction: column; gap: 16px; }
.award-panel { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; }
.award-panel h3 { margin: 0 0 10px; font-size: 15px; }
.award-panel h4 { margin: 16px 0 8px; font-size: 13px; color: var(--muted); }
.award-toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; margin-bottom: 10px; }
.award-toolbar select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; font-size: 13px; min-width: 220px; }
.hint-text { font-size: 12px; color: var(--muted); margin: 6px 0; }
.ok-text { color: #15803d; font-size: 13px; }
.snapshot { font-size: 12px; color: #475569; }
.link:disabled { color: #94a3b8; cursor: not-allowed; }
</style>
