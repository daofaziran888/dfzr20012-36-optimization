/** 风险来源确认单 / 规则试算 / 资格核验专用接口封装。 */
import { request } from './client'
import type { ActionResult } from '@/data/types'

// 后端行内带大量下划线结构化字段，这里以宽松索引承载，页面只强类型化常用字段。
export type AnyRow = Record<string, any>

export type RuleSource = AnyRow & {
  ref: string
  kind: string
  source_type: string
  rule_name: string
  shared_number: string
  version: string
  rule_code?: string
  rule_set_id?: number | null
  status: string
  formally_effective: boolean
  trial_usable?: boolean
  usable_marker?: boolean
  effective_scope: string
  label: string
  trigger_text?: string
}

export type SourceGroup = AnyRow & {
  shared_number: string
  version_label: string
  rule_name: string
  consistent: boolean
  consistency: string
  sources: RuleSource[]
  builtin: RuleSource | null
  legal_sources: RuleSource[]
  formal_source_refs: string[]
  draft_source_refs: string[]
}

export type SourceRegistry = {
  generated_at: string
  groups: SourceGroup[]
  dual_source_groups: number
  pending_legal_drafts: number
}

export type ConfirmationSheet = AnyRow & {
  id: number
  status: string
  确认单号: string
  场景: string
  规则名称: string
  同源编号: string
  来源类型: string
  实际规则: string
  生效范围: string
  资格判定: string
  确认状态: string
  命中依据: string
  条款摘录?: string
  申请人: string
  复核人?: string
  复核角色?: string
  复核结论?: string
  复核意见?: string
  复核时间?: string
  关联风险?: string
  关联建议?: string
  _kind?: string
  _source_ref?: string
  _reverify_of?: number | null
  _risk_id?: number | null
  _replacement_id?: number | null
  _basis?: AnyRow
  _events?: { at: string; type: string; operator: string; detail: string }[]
}

export type TrialFinding = AnyRow & {
  rule_id: string
  rule_name: string
  risk_level: string
  risk_category?: string
  matched_keywords?: string[]
  matched_patterns?: string[]
  matched_excerpts?: string[]
  suggestion?: string
  resolution?: string
  hit_level?: string
  source_ref?: string
  source_label?: string
  source_type?: string
  basis_text?: string
}

export type TrialRecord = AnyRow & {
  id: number
  status: string
  试算编号: string
  试算规则: string
  规则来源: string
  同源编号: string
  试算文本: string
  合同名称: string
  命中数量: number
  命中摘要: string
  试算人: string
  试算时间: string
  确认单号?: string
  状态标记?: string
  _findings?: TrialFinding[]
  _confirmation_ids?: number[]
  _confirmation_codes?: string[]
  confirmations?: ConfirmationSheet[]
}

export type AdoptionEligibility = {
  ok: boolean
  eligible: boolean
  message: string
  sheet: ConfirmationSheet | null
  verdict: { eligible: boolean; reason: string; sheet_code?: string }
  replacement_code: string
  trial_only: boolean
}

async function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return (await response.json()) as T
}

export async function loadRuleSources(): Promise<SourceRegistry> {
  const response = await request('/api/rule-sources')
  if (!response.ok) throw new Error('规则来源核对读取失败')
  return (await response.json()) as SourceRegistry
}

export async function loadConfirmations(): Promise<ConfirmationSheet[]> {
  const response = await request('/api/risk_confirmation?size=200')
  if (!response.ok) throw new Error('风险来源确认单读取失败')
  const payload = (await response.json()) as { items: ConfirmationSheet[] }
  return payload.items
}

export async function loadTrials(): Promise<TrialRecord[]> {
  const response = await request('/api/rule_trial?size=200')
  if (!response.ok) throw new Error('试算记录读取失败')
  const payload = (await response.json()) as { items: TrialRecord[] }
  return payload.items
}

export async function runTrial(values: Record<string, string>): Promise<ActionResult & { entry?: TrialRecord }> {
  return postJson('/api/rule_trial', { values })
}

export async function reverifySheet(sheetId: number, operator: string, sourceRef?: string): Promise<ActionResult & { entry?: ConfirmationSheet }> {
  return postJson(`/api/risk_confirmation/${sheetId}/reverify`, { operator, source_ref: sourceRef ?? null })
}

export async function registerRiskFromSheet(sheetId: number, operator: string, contractName?: string): Promise<ActionResult & { entry?: AnyRow }> {
  return postJson(`/api/risk_confirmation/${sheetId}/register`, { operator, contract_name: contractName ?? null })
}

export async function createTrialRevision(sheetId: number, operator: string): Promise<ActionResult & { entry?: AnyRow }> {
  return postJson(`/api/risk_confirmation/${sheetId}/trial-revision`, { operator })
}

export async function auditReview(
  sheetId: number,
  payload: { reviewer: string; role: string; opinion: string; decision?: string },
): Promise<ActionResult & { entry?: ConfirmationSheet }> {
  return postJson(`/api/risk_confirmation/${sheetId}/audit-review`, payload)
}

export async function checkAdoption(replacementId: number): Promise<AdoptionEligibility> {
  const response = await request(`/api/replacement/${replacementId}/adoption-eligibility`)
  if (!response.ok) throw new Error('送审资格校验失败')
  return (await response.json()) as AdoptionEligibility
}

export async function markRuleUsable(ruleId: number, operator: string, usable = true): Promise<ActionResult> {
  return postJson(`/api/rule_set/${ruleId}/mark-usable`, { operator, usable })
}
