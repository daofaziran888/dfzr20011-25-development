/** 河段天气缺报与补测交班：手机端待办、缺报核对、交班回看和派发。 */
import { request } from './client'
import type { EntryRow } from '@/data/types'

export type GapSection = {
  河段: string
  window: string
  has_reading: boolean
  reading_count: number
  reading_ids: number[]
  latest_reading: EntryRow | null
  /** 只有“成功读取且本时段无记录”才为 true；读取失败时一律为 false。 */
  confirmed_missing: boolean
  gap_status: string
  gap_status_code: 'has_reading' | 'no_reading' | 'unknown'
  read_failed?: boolean
  active_handover: EntryRow | null
  active_handover_status: string
  can_request_makeup: boolean
}

export type ReadCheck = {
  window: string
  read_status: '已读取' | '读取失败'
  read_status_code: 'ok' | 'read_failed'
  read_ok: boolean
  reason: 'read_failed' | 'no_reading_in_window' | 'all_readings_present'
  message: string
  checked_at: string
  sections: GapSection[]
  gaps: GapSection[]
  pending_count: number
  confirmed_gap_count: number
}

export type PendingMakeup = {
  count: number
  待领办: number
  待确认: number
  已领办: number
  待现场确认: number
  items: EntryRow[]
}

export type MakeupHistory = {
  handover: EntryRow
  reason: string
  read_check: Record<string, string>
  late_readings: EntryRow[]
  late_reporter: string
  dispatches: EntryRow[]
  still_needs_visit: boolean
  outcome: string
}

export function currentWindow(at = new Date()): string {
  const period = at.getHours() < 12 ? '上午' : '下午'
  const y = at.getFullYear()
  const m = String(at.getMonth() + 1).padStart(2, '0')
  const d = String(at.getDate()).padStart(2, '0')
  return `${y}-${m}-${d} ${period}`
}

/** 读取指定窗口的读数核对结果。readOk=false 表示离线读取失败。 */
export async function fetchReadCheck(
  window: string,
  options: { sections?: string[]; readOk?: boolean; source?: string } = {},
): Promise<ReadCheck> {
  const query = new URLSearchParams({ window })
  for (const section of options.sections ?? []) query.append('sections', section)
  if (options.readOk === false) query.set('read_ok', 'false')
  if (options.source) query.set('source', options.source)
  const response = await request(`/api/weather-makeup/read-check?${query}`)
  if (!response.ok) throw new Error('缺报核对读取失败')
  return await response.json()
}

export async function fetchPendingMakeups(): Promise<PendingMakeup> {
  const response = await request('/api/weather-makeup/pending')
  if (!response.ok) throw new Error('补测交班待办读取失败')
  return await response.json()
}

export async function fetchMakeupHistory(id: number): Promise<MakeupHistory> {
  const response = await request(`/api/weather-makeup/${id}/history`)
  if (!response.ok) throw new Error('补测交班回看读取失败')
  return await response.json()
}

export async function dispatchMakeup(
  id: number,
  options: { assignee?: string; operator?: string } = {},
): Promise<{ ok: boolean; message: string; entry?: EntryRow }> {
  const query = new URLSearchParams()
  if (options.assignee) query.set('assignee', options.assignee)
  if (options.operator) query.set('operator', options.operator)
  const response = await request(`/api/weather-makeup/${id}/dispatch?${query}`, {
    method: 'POST',
  })
  return await response.json()
}
