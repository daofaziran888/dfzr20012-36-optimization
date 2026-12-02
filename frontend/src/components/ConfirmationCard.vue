<template>
  <article class="confirm-card" :class="badgeClass" :data-testid="`confirmation-card-${sheet.id}`">
    <header class="confirm-card-head">
      <div class="confirm-title-line">
        <strong class="confirm-code">{{ sheet.确认单号 }}</strong>
        <span class="badge" :class="badgeClass">{{ sheet.确认状态 }} · {{ sheet.资格判定 }}</span>
        <span v-if="sheet._kind === 'trial'" class="badge badge-amber">试算预测</span>
        <span v-else-if="sheet._kind === 'reverify'" class="badge badge-blue">正式重新核验</span>
        <span v-else class="badge badge-green">正式凭据</span>
        <span v-if="sheet.复核结论" class="badge" :class="sheet.复核结论 === '复核通过' ? 'badge-green' : 'badge-red'">
          内审{{ sheet.复核结论 }}（{{ sheet.复核人 }}）
        </span>
      </div>
      <span class="confirm-scene">{{ sheet.场景 }} · {{ sheet.申请人 }}</span>
    </header>

    <dl class="confirm-meta">
      <div><dt>规则名称</dt><dd>{{ sheet.规则名称 }}</dd></div>
      <div><dt>同源编号</dt><dd>{{ sheet.同源编号 }}</dd></div>
      <div><dt>来源类型</dt><dd>{{ sheet.来源类型 }}</dd></div>
      <div><dt>实际规则</dt><dd>{{ sheet.实际规则 }}</dd></div>
      <div class="span-2"><dt>生效范围</dt><dd>{{ sheet.生效范围 }}</dd></div>
      <div class="span-2"><dt>命中依据（可预览）</dt><dd class="basis-text">{{ sheet.命中依据 }}</dd></div>
      <div v-if="excerpts.length" class="span-2">
        <dt>命中片段</dt>
        <dd>
          <span v-for="(item, idx) in excerpts" :key="idx" class="excerpt-chip">{{ item }}</span>
        </dd>
      </div>
      <div v-if="sheet.关联风险 || sheet.关联建议" class="span-2">
        <dt>关联单据</dt>
        <dd>
          <RouterLink v-if="sheet.关联风险" :to="'/risk_entry'" class="link">风险 {{ sheet.关联风险 }}</RouterLink>
          <span v-if="sheet.关联风险 && sheet.关联建议"> · </span>
          <RouterLink v-if="sheet.关联建议" :to="'/replacement'" class="link">建议 {{ sheet.关联建议 }}</RouterLink>
        </dd>
      </div>
    </dl>

    <div v-if="message" class="inline-message" :class="message.type" role="alert" :data-testid="`card-message-${sheet.id}`">
      {{ message.text }}
    </div>

    <!-- 内审复核：有资格的内审可复核试算与正式两类结果 -->
    <section class="audit-box" :data-testid="`audit-box-${sheet.id}`">
      <h4>内审复核</h4>
      <div class="audit-form">
        <input v-model="audit.reviewer" :data-testid="`audit-reviewer-${sheet.id}`" placeholder="复核人姓名（如：陈内审）" />
        <input v-model="audit.role" :data-testid="`audit-role-${sheet.id}`" placeholder="角色（须为内审/内部审计）" />
        <input v-model="audit.opinion" :data-testid="`audit-opinion-${sheet.id}`" placeholder="复核意见" />
        <button class="btn" type="button" :data-testid="`audit-review-${sheet.id}`" :disabled="busy === 'audit'" @click="doAudit">
          {{ busy === 'audit' ? '复核中…' : '提交内审复核' }}
        </button>
      </div>
      <p v-if="sheet.复核时间" class="audit-existing">
        已于 {{ sheet.复核时间 }} 由 {{ sheet.复核人 }}（{{ sheet.复核角色 }}）{{ sheet.复核结论 }}：{{ sheet.复核意见 }}
      </p>
    </section>

    <!-- 试算确认单的专属流程 -->
    <section v-if="sheet._kind === 'trial'" class="trial-actions">
      <div class="trial-warning">
        本单仅为试算预测：依据可预览，但不能在正式登记中生成建议，也不能作为采纳送审凭据。
      </div>
      <div class="action-row">
        <button class="btn" type="button" :data-testid="`create-trial-revision-${sheet.id}`" :disabled="busy === 'revision'" @click="doTrialRevision">
          {{ busy === 'revision' ? '生成中…' : '生成仅试算修订草稿' }}
        </button>
      </div>
      <div class="reverify-box">
        <h4>按正式来源重新核验（旧试算 → 正式确认单）</h4>
        <p class="hint">
          法务已在「审查规则」启用同一编号的草案后，在此明确申请按当前正式来源重新核验；
          旧单的试算结论保持不变，新确认单才是可登记、可送审的正式凭据。
        </p>
        <div class="audit-form">
          <input v-model="reverifyOperator" :data-testid="`reverify-operator-${sheet.id}`" placeholder="申请人（法务）" />
          <button
            class="btn primary"
            type="button"
            :data-testid="sheet.id === 1 ? 'reverify-formal' : `reverify-${sheet.id}`"
            :disabled="busy === 'reverify'"
            @click="doReverify"
          >
            {{ busy === 'reverify' ? '核验中…' : '按正式来源重新核验' }}
          </button>
        </div>
      </div>
    </section>

    <!-- 正式确认单：继续登记风险并生成正式建议 -->
    <section v-else class="formal-actions">
      <div class="action-row">
        <button
          class="btn primary"
          type="button"
          :data-testid="sheet._kind === 'reverify' ? 'continue-register' : `register-risk-${sheet.id}`"
          :disabled="busy === 'register'"
          @click="doRegister"
        >
          {{ busy === 'register' ? '办理中…' : '凭本确认单继续登记风险' }}
        </button>
        <RouterLink class="btn" :to="'/risk_entry'">前往风险记录页</RouterLink>
        <RouterLink class="btn" :to="'/replacement'">前往修正建议页</RouterLink>
      </div>
    </section>
  </article>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

import { runAction } from '@/api/backend-service'
import {
  auditReview,
  createTrialRevision,
  registerRiskFromSheet,
  reverifySheet,
  type ConfirmationSheet,
} from '@/api/risk-flow'

const props = defineProps<{ sheet: ConfirmationSheet; actor: string }>()
const emit = defineEmits<{ (event: 'refresh'): void }>()

const busy = ref<'' | 'audit' | 'reverify' | 'revision' | 'register'>('')
const message = ref<{ type: 'ok' | 'err'; text: string } | null>(null)
const audit = ref({
  reviewer: props.sheet.复核人 || props.actor,
  role: props.sheet.复核角色 || '内部审计',
  opinion: props.sheet.复核意见 || '',
})
const reverifyOperator = ref(props.actor)

const excerpts = computed<string[]>(() => {
  const basis = props.sheet._basis
  const list = basis?.matched_excerpts
  return Array.isArray(list) ? (list as string[]).slice(0, 3) : []
})

const badgeClass = computed(() => {
  if (props.sheet.资格判定 === '可正式登记') return 'card-formal'
  if (props.sheet.资格判定 === '资格失效') return 'card-invalid'
  return 'card-trial'
})

async function run(task: typeof busy.value, fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = task
  message.value = null
  try {
    await fn()
  } catch (error) {
    message.value = { type: 'err', text: error instanceof Error ? error.message : '操作失败' }
  } finally {
    busy.value = ''
  }
}

async function doAudit() {
  await run('audit', async () => {
    const result = await auditReview(props.sheet.id, {
      reviewer: audit.value.reviewer,
      role: audit.value.role,
      opinion: audit.value.opinion,
    })
    message.value = { type: result.ok ? 'ok' : 'err', text: result.message }
    if (result.ok) emit('refresh')
  })
}

async function doReverify() {
  await run('reverify', async () => {
    const result = await reverifySheet(props.sheet.id, reverifyOperator.value || props.actor)
    message.value = { type: result.ok ? 'ok' : 'err', text: result.message }
    if (result.ok) emit('refresh')
  })
}

async function doTrialRevision() {
  await run('revision', async () => {
    const result = await createTrialRevision(props.sheet.id, props.actor)
    message.value = { type: result.ok ? 'ok' : 'err', text: result.message }
    if (result.ok) emit('refresh')
  })
}

async function doRegister() {
  await run('register', async () => {
    const registered = await registerRiskFromSheet(props.sheet.id, props.actor)
    if (!registered.ok || !registered.entry) {
      message.value = { type: 'err', text: registered.message }
      return
    }
    const risk = registered.entry
    // 继续执行「登记风险」动作：资格闸口与建议生成共用本确认单。
    const confirmed = await runAction('risk_entry', Number(risk.id), '登记风险', { operator: props.actor })
    if (!confirmed.ok) {
      message.value = { type: 'err', text: `风险单 ${risk['登记编号']} 已创建但登记被拦截：${confirmed.message}` }
      return
    }
    message.value = {
      type: 'ok',
      text: `已办妥：风险 ${risk['登记编号']} 登记为已确认，并凭正式确认单 ${props.sheet.确认单号} 生成修正建议，可前往修正建议页采纳送审。`,
    }
    emit('refresh')
  })
}
</script>

<style scoped>
.confirm-card {
  background: #fff;
  border: 1px solid var(--border);
  border-left-width: 4px;
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 14px;
}
.confirm-card.card-trial { border-left-color: #d97706; }
.confirm-card.card-formal { border-left-color: #15803d; }
.confirm-card.card-invalid { border-left-color: #b42318; }
.confirm-card-head { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 8px; }
.confirm-title-line { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.confirm-code { font-family: 'IBM Plex Mono', monospace; font-size: 15px; }
.confirm-scene { color: var(--muted); font-size: 12px; }
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  border: 1px solid var(--border);
  background: #f1f5f9;
  color: #334155;
}
.badge-green { background: #e7f6ec; border-color: #a7d8b5; color: #166534; }
.badge-amber { background: #fef3c7; border-color: #f0d28a; color: #92400e; }
.badge-blue { background: #e0edff; border-color: #a9c6f5; color: #1d4ed8; }
.badge-red { background: #fde8e6; border-color: #f3b4ad; color: #b42318; }
.confirm-meta { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 18px; margin: 0 0 10px; }
.confirm-meta dt { font-size: 12px; color: var(--muted); }
.confirm-meta dd { margin: 2px 0 0; font-size: 13px; line-height: 1.55; }
.span-2 { grid-column: 1 / -1; }
.basis-text { color: #334155; }
.excerpt-chip {
  display: inline-block;
  margin: 2px 6px 2px 0;
  padding: 2px 8px;
  background: #f8fafc;
  border: 1px dashed var(--border);
  border-radius: 6px;
  font-size: 12px;
}
.inline-message { margin: 8px 0; padding: 8px 12px; border-radius: 8px; font-size: 13px; line-height: 1.6; }
.inline-message.ok { background: #e7f6ec; color: #166534; border: 1px solid #a7d8b5; }
.inline-message.err { background: #fde8e6; color: #b42318; border: 1px solid #f3b4ad; }
.audit-box, .reverify-box { margin-top: 10px; padding: 10px 12px; background: #f8fafc; border: 1px solid var(--border); border-radius: 8px; }
.audit-box h4, .reverify-box h4 { margin: 0 0 8px; font-size: 13px; }
.audit-form { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.audit-form input { flex: 1 1 140px; min-width: 120px; border: 1px solid #9eafa4; border-radius: 6px; padding: 7px 9px; font: inherit; }
.audit-existing { margin: 8px 0 0; font-size: 12px; color: var(--muted); }
.trial-warning { background: #fff7ed; border: 1px solid #f0d28a; color: #92400e; padding: 8px 12px; border-radius: 8px; font-size: 13px; margin-bottom: 8px; }
.hint { font-size: 12px; color: var(--muted); line-height: 1.6; margin: 0 0 8px; }
.action-row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
.action-row .btn { text-decoration: none; display: inline-flex; align-items: center; }
@media (max-width: 720px) { .confirm-meta { grid-template-columns: 1fr; } }
</style>
