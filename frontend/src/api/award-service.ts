import { request } from './client'

export type AwardItem = {
  id: number
  批次id: number
  关联赛事: string
  奖项名称: string
  证书类型: string
  排名单id: number
  队伍名称: string
  名次: string
  总积分: string
  排名快照: string
  status: string
  当前有效: boolean
  处理回次: number
  交付回次: number | null
  印件工单id: number | null
  关联证书id: number | null
  更正自: number | null
  更正去向: number | null
  备注说明: string
  变更类型?: string
  可登记颁发?: boolean
  当前冠军证?: boolean
  印件工单?: PrintOrder | null
}

export type PrintOrder = {
  id: number
  批次id: number
  奖项id: number
  关联赛事: string
  队伍名称: string
  名次: string
  证书类型: string
  status: string
  需出印: boolean
  已出印数量: number
  回次: number
  可复用: boolean
  复用去向: number | null
  复用自工单: number | null
  续接工单: number | null
  废件: { 数量: number; 交回状态: string; 交回时间: string | null; 交回指引: string }
  停印说明: string
  是否还需出印: boolean
  当前队伍名称: string
}

export type ReceiptLine = {
  奖项id: number
  奖项名称: string
  队伍名称: string
  名次: string
  证书类型: string
  排名快照: string
  当前有效: boolean
  状态: string
  印件状态: string
  变更类型: string
  处理回次: number
  交付回次: number | null
  印件工单id: number | null
  工单状态: string | null
  可登记颁发: boolean
  仍可登记颁发?: boolean
}

export type AwardReceipt = {
  id: number
  批次id: number
  关联赛事: string
  回次: number
  生成时间: string
  已交付: number
  待复核: number
  未办理: number
  items: ReceiptLine[]
  可继续核对?: ReceiptLine[]
}

export type AwardBatch = {
  id: number
  关联赛事: string
  status: string
  回次: number
  提交时间: string
  奖项数: number
  当前有效奖项数: number
  已交付: number
  待复核: number
  未办理: number
}

export type AwardBatchDetail = {
  ok: boolean
  batch: { id: number; 关联赛事: string; status: string; 回次: number; 提交时间: string }
  items: AwardItem[]
  receipt: AwardReceipt | null
  重开核对: Record<string, AwardItem[]>
  summary: AwardBatch
}

export type AwardOperationResult = {
  ok: boolean
  message: string
  entry?: {
    batch?: { id: number; 关联赛事: string; status: string; 回次: number }
    items?: AwardItem[]
    receipt?: AwardReceipt
    new_order?: PrintOrder
    old_order?: PrintOrder | null
    new_item?: AwardItem
    old_item?: AwardItem
    certificate?: Record<string, unknown>
    [key: string]: unknown
  }
  // 兼容未包装的返回
  batch?: { id: number }
  items?: AwardItem[]
  receipt?: AwardReceipt
}

export type AwardEvent = {
  id: number
  赛事名称: string
  status: string
  结束日期?: string
}

export type AwardRanking = {
  id: number
  关联赛事: string
  队伍名称: string
  排名: string
  总积分: string
  排名快照?: string
  status: string
}

async function read<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(payload?.detail || payload?.message || `接口返回 ${response.status}`)
  }
  return payload as T
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return read<T>(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
}

export function listAwardEvents(): Promise<{ items: AwardEvent[]; total: number }> {
  return read('/api/event?size=200')
}

export function listEventRankings(event: string): Promise<{ items: AwardRanking[]; total: number }> {
  const query = new URLSearchParams({ 关联赛事: event, size: '200' }).toString()
  return read(`/api/ranking?${query}`)
}

export function listBatches(event?: string): Promise<{ items: AwardBatch[]; total: number }> {
  const query = event ? `?event=${encodeURIComponent(event)}` : ''
  return read(`/api/award/batches${query}`)
}

export function getBatch(batchId: number): Promise<AwardBatchDetail> {
  return read(`/api/award/batches/${batchId}`)
}

export function submitBatch(
  event: string,
  rankingIds: number[],
  remark?: string,
): Promise<AwardOperationResult> {
  return post('/api/award/batches', {
    event,
    ranking_ids: rankingIds,
    remark: remark || null,
  })
}

export function processBatch(batchId: number, itemIds: number[] = []): Promise<AwardOperationResult> {
  return post(`/api/award/batches/${batchId}/process`, { item_ids: itemIds })
}

export function correctAward(
  batchId: number,
  payload: { item_id?: number; new_ranking_id?: number; reason?: string },
): Promise<AwardOperationResult> {
  return post(`/api/award/batches/${batchId}/correct`, payload)
}

export function listReceipts(batchId: number): Promise<{ items: AwardReceipt[]; total: number; latest: AwardReceipt | null }> {
  return read(`/api/award/batches/${batchId}/receipts`)
}

export function issueItem(itemId: number, receiptId?: number): Promise<AwardOperationResult> {
  return post(`/api/award/items/${itemId}/issue`, { receipt_id: receiptId ?? null })
}

export function failItem(itemId: number, reason?: string): Promise<any> {
  return post(`/api/award/items/${itemId}/fail`, { reason: reason || null })
}

export function listOrders(event?: string): Promise<{ items: PrintOrder[]; total: number }> {
  return read(`/api/award/orders${event ? `?event=${encodeURIComponent(event)}` : ''}`)
}

export function stopOrder(orderId: number, reason?: string): Promise<AwardOperationResult> {
  return post(`/api/award/orders/${orderId}/stop`, { reason: reason || null })
}

export function completeOrder(orderId: number): Promise<AwardOperationResult> {
  return post(`/api/award/orders/${orderId}/complete`)
}

export function returnWaste(orderId: number): Promise<AwardOperationResult> {
  return post(`/api/award/orders/${orderId}/return-waste`)
}

export function retargetOrder(orderId: number, itemId: number): Promise<any> {
  return post(`/api/award/orders/${orderId}/retarget`, { item_id: itemId })
}

export function listPendingIssues(event?: string): Promise<{
  items: AwardItem[]
  total: number
  champion: AwardItem | null
  summary: { 可登记颁发: number; 当前冠军证: number | null }
}> {
  return read(`/api/award/pending-issues${event ? `?event=${encodeURIComponent(event)}` : ''}`)
}
