<template>
  <section class="page" data-testid="trial-page">
    <header class="page-head">
      <div>
        <h2>规则试算台</h2>
        <p class="page-desc">
          法务可选择内置规则或法务草案来源对条款试算、预览命中依据。试算结果只形成「风险来源确认单·仅试算预测」，
          不进入正式登记与修订；草案正式启用后，可在旧试算记录上明确申请按正式来源重新核验。
        </p>
      </div>
      <div class="page-actions actor-bar">
        <label class="actor-field">
          <span>当前操作法务</span>
          <input v-model="actor" data-testid="trial-actor" placeholder="如：张法务" @change="saveActor" />
        </label>
        <button class="btn" type="button" data-testid="refresh-trial" @click="reload">刷新</button>
      </div>
    </header>

    <div v-if="pageError" class="inline-message err" role="alert" data-testid="trial-page-error">{{ pageError }}</div>

    <form class="trial-form panel" data-testid="trial-form" @submit.prevent="submitTrial">
      <div class="trial-form-grid">
        <label class="create-field source-field">
          <span>试算规则来源（同一编号的两个来源）</span>
          <select v-model="form.sourceRef" data-testid="trial-source">
            <optgroup v-for="group in registry?.groups ?? []" :key="group.shared_number" :label="`${group.shared_number} ${group.rule_name}`">
              <option v-for="source in group.sources" :key="source.ref" :value="source.ref">
                {{ source.source_type }}｜{{ source.rule_code || source.ref }}｜{{ source.status }}｜{{ source.label.split('（')[0] }}
              </option>
            </optgroup>
          </select>
        </label>
        <label class="create-field">
          <span>合同/条款名称</span>
          <input v-model="form.contractName" data-testid="trial-contract-name" placeholder="旧试算-赔偿范围条款" />
        </label>
        <label class="create-field">
          <span>试算人</span>
          <input v-model="form.operator" data-testid="trial-operator" :placeholder="actor" />
        </label>
      </div>
      <label class="create-field">
        <span>试算条款文本（依据匹配）</span>
        <textarea v-model="form.clauseText" rows="4" data-testid="trial-clause" :placeholder="SAMPLE_CLAUSE"></textarea>
      </label>
      <div class="page-actions">
        <button class="btn primary" type="submit" data-testid="run-trial" :disabled="running">
          {{ running ? '试算中…' : '开始试算（预览依据）' }}
        </button>
        <button class="btn ghost" type="button" @click="fillSample">填入第8条赔偿范围样例</button>
      </div>
    </form>

    <div v-if="lastTrial" class="last-trial panel" data-testid="last-trial">
      <h3>本次试算结果：{{ lastTrial.试算编号 }}（命中 {{ lastTrial.命中数量 }} 项）</h3>
      <p class="hint">{{ lastTrial.命中摘要 }}</p>
      <div v-for="(finding, idx) in lastTrial._findings ?? []" :key="idx" class="finding-card" data-testid="trial-finding">
        <div class="finding-head">
          <strong>{{ finding.rule_name }}</strong>
          <span class="badge" :class="finding.risk_level === '高风险' ? 'badge-red' : finding.risk_level === '中风险' ? 'badge-amber' : 'badge-blue'">
            {{ finding.risk_level }}
          </span>
          <span class="badge badge-amber">{{ finding.source_type }} · {{ finding.source_ref }}</span>
        </div>
        <p class="basis-text" data-testid="basis-preview">{{ finding.basis_text || finding.resolution }}</p>
        <ul v-if="finding.matched_excerpts?.length" class="excerpt-list">
          <li v-for="(ex, i) in finding.matched_excerpts" :key="i">{{ ex }}</li>
        </ul>
        <p class="hint">修正方向（仅预览，不生成正式建议）：{{ finding.resolution }}</p>
      </div>
      <p v-if="!lastTrial._findings?.length" class="empty-state">该条款未命中所选来源的规则。</p>
      <ConfirmationCard
        v-for="sheet in lastSheets"
        :key="sheet.id"
        :sheet="sheet"
        :actor="form.operator || actor"
        @refresh="reload"
      />
    </div>

    <section class="trial-history">
      <h3 class="section-title">旧试算记录与风险来源确认单（{{ trials.length }}）</h3>
      <p class="hint">
        每张确认单都写明实际规则、生效范围与冻结的资格判定；点击卡片内按钮可复核、生成试算修订、
        申请正式重新核验或凭正式单继续登记。
      </p>
      <div v-for="trial in trials" :key="trial.id" class="trial-record" :data-testid="`trial-record-${trial.id}`">
        <header class="trial-record-head">
          <strong>{{ trial.试算编号 }}</strong>
          <span class="badge badge-amber">{{ trial.状态标记 || trial.status }}</span>
          <span>{{ trial.试算人 }} · {{ trial.试算时间 }}</span>
          <span>命中 {{ trial.命中数量 }} 项 · 确认单 {{ trial.确认单号 || '—' }}</span>
        </header>
        <p class="trial-rule-line">试算来源：{{ trial.试算规则 }}</p>
        <p class="trial-clause-line">条款：{{ trial.试算文本 }}</p>
        <ConfirmationCard
          v-for="sheet in sheetsForTrial(trial)"
          :key="sheet.id"
          :sheet="sheet"
          :actor="actor"
          @refresh="reload"
        />
        <p v-if="!sheetsForTrial(trial).length" class="hint">该次试算未出具确认单（未命中）。</p>
      </div>
      <p v-if="!trials.length" class="empty-state">暂无试算记录，先在上方发起一次试算。</p>
    </section>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import ConfirmationCard from '@/components/ConfirmationCard.vue'
import {
  loadConfirmations,
  loadRuleSources,
  loadTrials,
  runTrial,
  type ConfirmationSheet,
  type SourceRegistry,
  type TrialRecord,
} from '@/api/risk-flow'

const ACTOR_KEY = 'workbench-actor'
const SAMPLE_CLAUSE =
  '第8条 赔偿范围：因乙方违约导致甲方损失的赔偿范围在本合同中未作明确规定，双方同意按实际发生的损失计算。'

const actor = ref(localStorage.getItem(ACTOR_KEY) || '张法务')
const registry = ref<SourceRegistry | null>(null)
const trials = ref<TrialRecord[]>([])
const sheets = ref<ConfirmationSheet[]>([])
const pageError = ref('')
const running = ref(false)
const lastTrial = ref<TrialRecord | null>(null)

const form = ref({
  sourceRef: 'rule_set:6',
  contractName: '旧试算-赔偿范围条款',
  clauseText: SAMPLE_CLAUSE,
  operator: actor.value,
})

const lastSheets = ref<ConfirmationSheet[]>([])

function saveActor() {
  localStorage.setItem(ACTOR_KEY, actor.value)
  form.value.operator = actor.value
}

function fillSample() {
  form.value.clauseText = SAMPLE_CLAUSE
}

function sheetsForTrial(trial: TrialRecord): ConfirmationSheet[] {
  const ids = new Set<number>(trial._confirmation_ids ?? [])
  const byTrial = sheets.value.filter((sheet) => sheet._trial_id === trial.id || ids.has(sheet.id))
  if (byTrial.length) return byTrial
  return (trial.confirmations ?? []) as ConfirmationSheet[]
}

async function reload() {
  pageError.value = ''
  try {
    const [sources, trialRows, sheetRows] = await Promise.all([
      loadRuleSources(),
      loadTrials(),
      loadConfirmations(),
    ])
    registry.value = sources
    trials.value = trialRows.sort((a, b) => Number(b.id) - Number(a.id))
    sheets.value = sheetRows
    // 若默认来源在注册表中不存在（例如后端被重置），回退到第一个法务/内置来源。
    if (!sources.groups.some((g) => g.sources.some((s) => s.ref === form.value.sourceRef))) {
      const first = sources.groups.flatMap((g) => g.sources)[0]
      if (first) form.value.sourceRef = first.ref
    }
  } catch (error) {
    pageError.value = error instanceof Error ? error.message : '试算台数据读取失败'
  }
}

async function submitTrial() {
  running.value = true
  pageError.value = ''
  try {
    const result = await runTrial({
      规则来源: form.value.sourceRef,
      合同名称: form.value.contractName,
      试算文本: form.value.clauseText,
      试算人: form.value.operator || actor.value,
    })
    if (!result.ok || !result.entry) {
      pageError.value = result.message
      return
    }
    lastTrial.value = result.entry
    lastSheets.value = (result.entry.confirmations ?? []) as ConfirmationSheet[]
    await reload()
    // reload 后用最新台账补齐本次卡片
    const ids = new Set<number>(result.entry._confirmation_ids ?? [])
    lastSheets.value = sheets.value.filter((sheet) => ids.has(sheet.id))
  } catch (error) {
    pageError.value = error instanceof Error ? error.message : '试算失败'
  } finally {
    running.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.actor-bar { align-items: flex-end; gap: 10px; }
.actor-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.actor-field input { border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; font: inherit; min-width: 150px; }
.panel { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 16px; margin-bottom: 16px; }
.trial-form-grid { display: grid; grid-template-columns: 2fr 1fr 1fr; gap: 12px; }
.source-field select, .create-field textarea, .create-field input {
  width: 100%; border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; font: inherit; background: #fff;
}
.create-field textarea { resize: vertical; }
.last-trial h3, .section-title { margin: 0 0 8px; font-size: 16px; }
.finding-card { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin: 8px 0; background: #fbfdfb; }
.finding-head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.basis-text { font-size: 13px; line-height: 1.6; margin: 4px 0; color: #334155; }
.excerpt-list { margin: 4px 0; padding-left: 18px; font-size: 12px; color: #475569; }
.hint { font-size: 12px; color: var(--muted); line-height: 1.6; }
.trial-history { margin-top: 8px; }
.trial-record { background: transparent; border-top: 1px solid var(--border); padding: 14px 0; }
.trial-record-head { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-size: 13px; }
.trial-rule-line { font-size: 13px; margin: 6px 0 2px; }
.trial-clause-line { font-size: 12px; color: var(--muted); margin: 0 0 8px; line-height: 1.6; }
.inline-message { padding: 10px 14px; border-radius: 8px; font-size: 13px; margin-bottom: 12px; }
.inline-message.err { background: #fde8e6; color: #b42318; border: 1px solid #f3b4ad; }
@media (max-width: 900px) { .trial-form-grid { grid-template-columns: 1fr; } }
</style>
