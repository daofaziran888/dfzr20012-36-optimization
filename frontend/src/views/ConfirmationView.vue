<template>
  <section class="page" data-testid="confirmation-page">
    <header class="page-head">
      <div>
        <h2>风险来源确认单</h2>
        <p class="page-desc">
          规则选择与风险登记共用的一份资格台账：每张单说明实际规则、来源、生效范围与冻结的资格判定，
          风险登记和建议采纳按同一判断执行；试算单不会因草案事后启用而被追认。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="refresh-confirmations" @click="reload">刷新台账</button>
        <RouterLink class="btn primary" :to="'/trial'">前往规则试算</RouterLink>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">确认单总数</span><strong class="stat-value">{{ sheets.length }}</strong></article>
      <article class="stat-card"><span class="stat-label">正式凭据</span><strong class="stat-value formal-count">{{ formalCount }}</strong></article>
      <article class="stat-card"><span class="stat-label">仅试算预测</span><strong class="stat-value trial-count">{{ trialCount }}</strong></article>
      <article class="stat-card"><span class="stat-label">已内审复核</span><strong class="stat-value">{{ auditedCount }}</strong></article>
    </div>

    <div v-if="pageError" class="inline-message err" role="alert" data-testid="confirmation-page-error">{{ pageError }}</div>

    <section class="panel source-panel" data-testid="source-registry">
      <h3>同一编号的两处来源核对</h3>
      <p class="hint">
        「规则命中待办的规则来源」与「试算规则状态」此前各写一遍；这里按同源编号把内置规则与法务规则对齐，
        风险登记以确认单记录的实际来源为准。
      </p>
      <div class="source-groups">
        <article
          v-for="group in registry?.groups ?? []"
          :key="group.shared_number"
          class="source-group"
          :class="{ 'source-dual': group.legal_sources.length > 0 }"
          :data-testid="`source-group-${group.shared_number}`"
        >
          <header>
            <strong>{{ group.shared_number }} · {{ group.rule_name }}</strong>
            <span class="badge" :class="group.consistent ? 'badge-green' : 'badge-amber'">{{ group.consistency }}</span>
          </header>
          <ul class="source-list">
            <li v-for="source in group.sources" :key="source.ref">
              <span class="badge" :class="source.formally_effective ? 'badge-green' : 'badge-amber'">
                {{ source.source_type }}｜{{ source.status }}
              </span>
              <span class="source-label">{{ source.label }}</span>
              <span class="source-scope">{{ source.effective_scope }}</span>
            </li>
          </ul>
        </article>
      </div>
    </section>

    <form class="filter-bar" @submit.prevent>
      <label class="filter-item">
        <span>资格判定</span>
        <select v-model="verdictFilter" data-testid="confirmation-filter-verdict">
          <option value="">全部</option>
          <option value="可正式登记">可正式登记</option>
          <option value="仅试算预测">仅试算预测</option>
        </select>
      </label>
      <label class="filter-item">
        <span>场景</span>
        <select v-model="sceneFilter" data-testid="confirmation-filter-scene">
          <option value="">全部</option>
          <option value="规则试算">规则试算</option>
          <option value="正式扫描">正式扫描</option>
          <option value="正式重新核验">正式重新核验</option>
        </select>
      </label>
    </form>

    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>确认单号</th><th>场景</th><th>规则名称</th><th>同源编号</th><th>来源类型</th>
            <th>实际规则 / 生效范围</th><th>资格判定</th><th>申请人</th><th>复核</th><th>关联</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="sheet in filteredSheets"
            :key="sheet.id"
            :data-testid="`confirmation-row-${sheet.id}`"
            :data-verdict="sheet.资格判定"
          >
            <td>{{ sheet.确认单号 }}</td>
            <td>{{ sheet.场景 }}</td>
            <td>{{ sheet.规则名称 }}</td>
            <td>{{ sheet.同源编号 }}</td>
            <td>{{ sheet.来源类型 }}</td>
            <td>
              <div>{{ sheet.实际规则 }}</div>
              <div class="cell-hint">{{ sheet.生效范围 }}</div>
            </td>
            <td>
              <span class="badge" :class="sheet.资格判定 === '可正式登记' ? 'badge-green' : 'badge-amber'">
                {{ sheet.确认状态 }} / {{ sheet.资格判定 }}
              </span>
            </td>
            <td>{{ sheet.申请人 }}</td>
            <td>{{ sheet.复核结论 ? `${sheet.复核结论}（${sheet.复核人}）` : '—' }}</td>
            <td>
              <RouterLink v-if="sheet.关联风险" :to="'/risk_entry'" class="link">{{ sheet.关联风险 }}</RouterLink>
              <span v-if="sheet.关联风险 && sheet.关联建议"> / </span>
              <RouterLink v-if="sheet.关联建议" :to="'/replacement'" class="link">{{ sheet.关联建议 }}</RouterLink>
              <span v-if="!sheet.关联风险 && !sheet.关联建议">—</span>
            </td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`open-confirmation-${sheet.id}`" @click="openDetail(sheet)">
                查看/办理
              </button>
            </td>
          </tr>
          <tr v-if="!filteredSheets.length">
            <td colspan="11" class="empty-state">没有符合条件的风险来源确认单</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="detail" class="modal-backdrop" data-testid="confirmation-detail-modal" @click.self="detail = null">
      <div class="modal modal-wide">
        <div class="modal-head">
          <h3>确认单 {{ detail.确认单号 }}</h3>
          <button class="btn ghost" type="button" data-testid="close-confirmation-detail" @click="detail = null">关闭</button>
        </div>
        <ConfirmationCard :sheet="detail" :actor="actor" @refresh="handleCardRefresh" />
        <details v-if="detail._events?.length" class="events-box">
          <summary>核验留痕（{{ detail._events.length }}）</summary>
          <ul>
            <li v-for="(event, idx) in detail._events" :key="idx">
              <span class="event-time">{{ event.at }}</span>｜{{ event.operator }}｜{{ event.detail }}
            </li>
          </ul>
        </details>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import ConfirmationCard from '@/components/ConfirmationCard.vue'
import {
  loadConfirmations,
  loadRuleSources,
  type ConfirmationSheet,
  type SourceRegistry,
} from '@/api/risk-flow'

const ACTOR_KEY = 'workbench-actor'
const actor = ref(localStorage.getItem(ACTOR_KEY) || '张法务')
const registry = ref<SourceRegistry | null>(null)
const sheets = ref<ConfirmationSheet[]>([])
const pageError = ref('')
const verdictFilter = ref('')
const sceneFilter = ref('')
const detail = ref<ConfirmationSheet | null>(null)

const formalCount = computed(() => sheets.value.filter((s) => s.资格判定 === '可正式登记').length)
const trialCount = computed(() => sheets.value.filter((s) => s.资格判定 === '仅试算预测').length)
const auditedCount = computed(() => sheets.value.filter((s) => s.复核结论).length)

const filteredSheets = computed(() =>
  sheets.value.filter(
    (sheet) =>
      (!verdictFilter.value || sheet.资格判定 === verdictFilter.value) &&
      (!sceneFilter.value || sheet.场景 === sceneFilter.value),
  ),
)

function openDetail(sheet: ConfirmationSheet) {
  detail.value = sheet
}

async function reload() {
  pageError.value = ''
  try {
    const [sources, rows] = await Promise.all([loadRuleSources(), loadConfirmations()])
    registry.value = sources
    sheets.value = rows.sort((a, b) => Number(b.id) - Number(a.id))
    if (detail.value) {
      detail.value = sheets.value.find((s) => s.id === detail.value?.id) ?? null
    }
  } catch (error) {
    pageError.value = error instanceof Error ? error.message : '确认单台账读取失败'
  }
}

async function handleCardRefresh() {
  await reload()
}

onMounted(reload)
</script>

<style scoped>
.inline-message { padding: 10px 14px; border-radius: 8px; font-size: 13px; margin-bottom: 12px; }
.inline-message.err { background: #fde8e6; color: #b42318; border: 1px solid #f3b4ad; }
.panel { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 16px; margin-bottom: 16px; }
.panel h3 { margin: 0 0 6px; font-size: 16px; }
.hint { font-size: 12px; color: var(--muted); line-height: 1.6; }
.source-groups { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 10px; margin-top: 10px; }
.source-group { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; background: #fbfdfb; }
.source-group.source-dual { border-color: #d9b87a; background: #fffdf5; }
.source-group header { display: flex; justify-content: space-between; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.source-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.source-list li { display: flex; flex-direction: column; gap: 2px; font-size: 12px; line-height: 1.5; }
.source-label { font-weight: 600; }
.source-scope { color: var(--muted); }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; border: 1px solid var(--border); background: #f1f5f9; color: #334155; width: fit-content; }
.badge-green { background: #e7f6ec; border-color: #a7d8b5; color: #166534; }
.badge-amber { background: #fef3c7; border-color: #f0d28a; color: #92400e; }
.cell-hint { font-size: 11px; color: var(--muted); margin-top: 2px; }
.modal-wide { width: min(860px, 100%); }
.modal-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.modal-head h3 { margin: 0; }
.events-box { margin-top: 10px; font-size: 12px; }
.events-box summary { cursor: pointer; font-weight: 600; margin-bottom: 6px; }
.events-box ul { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; }
.event-time { color: var(--muted); font-family: 'IBM Plex Mono', monospace; }
.filter-bar select { padding: 6px 10px; border: 1px solid #9eafa4; border-radius: 6px; font: inherit; }
</style>
