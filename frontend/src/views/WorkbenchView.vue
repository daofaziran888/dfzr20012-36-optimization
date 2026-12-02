<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <label class="actor-field">
          <span>当前操作人</span>
          <input
            v-model="actor"
            class="actor-input"
            data-testid="actor-name"
            placeholder="法务/内审姓名"
            @change="saveActor"
          />
        </label>
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th v-if="meta.key === 'replacement'" data-testid="credential-column">送审资格</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td v-if="meta.key === 'replacement'" class="credential-cell">
            <button
              class="link"
              type="button"
              :data-testid="`check-adoption-${row.id}`"
              :disabled="checkingId === Number(row.id)"
              @click="checkEligibility(row)"
            >
              {{ checkingId === Number(row.id) ? '校验中…' : '校验送审资格' }}
            </button>
            <span
              v-if="eligibilityMap[Number(row.id)]"
              class="credential-verdict"
              :class="eligibilityMap[Number(row.id)].eligible ? 'verdict-ok' : 'verdict-deny'"
              :data-testid="`adoption-verdict-${row.id}`"
            >
              {{ eligibilityMap[Number(row.id)].eligible ? '有正式凭据，可采纳' : '无正式送审资格' }}
            </span>
            <span v-if="eligibilityMap[Number(row.id)] && !eligibilityMap[Number(row.id)].eligible" class="credential-reason">
              {{ eligibilityMap[Number(row.id)].message }}
            </span>
          </td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + (meta.key === 'replacement' ? 3 : 2)" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span class="foot-messages">
        <span v-if="noticeMessage" class="notice-text" data-testid="action-notice">{{ noticeMessage }}</span>
        <span v-if="errorMessage" class="error-text" data-testid="action-error">{{ errorMessage }}</span>
      </span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { checkAdoption } from '@/api/risk-flow'
import type { EntryRow } from '@/data/types'

const ACTOR_KEY = 'workbench-actor'
const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const noticeMessage = ref('')
const actor = ref(localStorage.getItem(ACTOR_KEY) || '张法务')
const eligibilityMap = ref<Record<number, { eligible: boolean; message: string }>>({})
const checkingId = ref<number | null>(null)
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

function saveActor() {
  localStorage.setItem(ACTOR_KEY, actor.value.trim())
}
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action, {
      operator: actor.value.trim() || '法务',
      actor: actor.value.trim() || '法务',
    })
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message || `「${action}」已完成`
    await reload()
    if (meta.key === 'replacement') {
      eligibilityMap.value = { ...eligibilityMap.value, [Number(row.id)]: { eligible: true, message: '' } }
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function checkEligibility(row: EntryRow) {
  const id = Number(row.id)
  checkingId.value = id
  errorMessage.value = ''
  try {
    const verdict = await checkAdoption(id)
    eligibilityMap.value = {
      ...eligibilityMap.value,
      [id]: { eligible: verdict.eligible, message: verdict.message },
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '资格校验失败'
  } finally {
    checkingId.value = null
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
