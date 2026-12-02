# 合同风险条款审查台

法务、业务人员和签约方在审查台中对合同条款进行文本比对、风险提示和条款修正，系统基于本地规则匹配识别常见条款陷阱并提供替换建议。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 合同登记 | `contract` | 合同 | 合同名称、签约主体、合同金额 |
| 条款扫描 | `clause_scanner` | 扫描报告 | 被扫合同、扫描范围、扫描结果 |
| 风险记录 | `risk_entry` | 风险条目 | 风险类型、涉及条款、严重程度 |
| 修正建议 | `replacement` | 建议条目 | 原文摘录、风险说明、修正方案 |
| 审查规则 | `rule_set` | 规则 | 规则名称、适用情形、触发条件 |
| 模板管理 | `template` | 模板 | 模板名称、合同类型、版本号 |
| 版本比对 | `compare` | 比对记录 | 基准版本、对比版本、差异数量 |
| 审批流程 | `approval` | 审批节点 | 审批人、审批意见、审批时间 |
| 签章管理 | `stamp` | 签章记录 | 签章类型、用章时间、用章人员 |
| 签约方信息 | `party_info` | 签约方 | 主体名称、统一代码、法定代表人 |
| 归档记录 | `archive` | 归档 | 归档分类、保存位置、保管期限 |
| 到期提醒 | `expiry` | 提醒记录 | 关联合同、到期性质、提醒日期 |
| 条款冲突 | `conflict` | 冲突记录 | 冲突条款、冲突根源、协商方案 |
| 补充协议 | `amendment` | 补充协议 | 原始合同、补充内容、签署日期 |
| 争议案件 | `dispute` | 案件 | 案由、涉案合同、标的金额 |
| 风险统计 | `statistics` | 统计报告 | 统计周期、合同总数、风险合同数 |
| 外聘意见 | `external_opinion` | 意见书 | 律所名称、出具日期、法律意见 |
| 案例库 | `knowledge` | 案例 | 案例名称、案由分类、裁判结果 |
| 规则试算 | `rule_trial` | 试算记录 | 试算来源、条款文本、命中依据、试算人 |
| 来源确认单 | `risk_confirmation` | 风险来源确认单 | 实际规则、同源编号、生效范围、资格判定 |

## 风险来源确认单（规则选择与风险登记共用资格核验）

同一业务编号允许两个规则来源并存：内置引擎规则（如 `R014` / 版本 `vR014`，
`app/services/rule_engine.py`，系统导入即正式有效）与法务在「审查规则」中录入的
草案（如 `RULE-0006`，生效版本 `vR014`，状态草稿，启用后成为法务正式来源）。
旧实现里「命中所用规则来源」和「试算规则状态」各写一遍，风险登记无法核对两处是否一致。

现在规则选择、试算、风险登记与建议采纳共用一份**风险来源确认单**
（`app/services/confirmation.py`，模块 key `risk_confirmation`）：

- 每份确认单冻结记录：实际来源（`builtin:R014` / `rule_set:6`）、同源编号、
  生效范围、命中依据（关键词/模式/片段）、出具时的来源状态与资格判定。
- **试算**（页面 `/trial`，`RuleTrialService`，`POST /api/rule_trial`）只产出
  `场景=规则试算 / 资格=仅试算预测` 的确认单，可预览依据、供有资格的内审复核
  （`POST /api/risk_confirmation/{id}/audit-review`，角色须含「内审/审计」），
  但不写正式风险、不生成正式建议；可显式生成「仅试算修订草稿」
  （`POST /api/risk_confirmation/{id}/trial-revision`）供建议页核对。
- 风险登记（`RiskEntryService`）与建议采纳（`ReplacementService`）调用同一个
  `verify_credential` 判定：确认单必须是正式凭据（`正式确认`/`重新核验正式` +
  `可正式登记`），且引用来源当前仍正式有效。采纳时会独立重新校验，
  草稿的「试用可用」标记（`POST /api/rule_set/{id}/mark-usable`）或事后启用
  都不能把旧试算单追认成正式凭据。
- 法务启用草案后，在旧试算页面明确「按正式来源重新核验」
  （`POST /api/risk_confirmation/{id}/reverify`）会出具一份新的
  `重新核验正式` 确认单（`_reverify_of` 指向旧单，旧单判定保持不变）；
  再凭新单 `POST /api/risk_confirmation/{id}/register` 建风险并执行
  `登记风险`，即生成绑定同一确认单的正式修正建议，可采纳→审批→签章。
- 来源注册表与两处一致性核对：`GET /api/rule-sources`；
  建议采纳前的只读资格校验：`GET /api/replacement/{id}/adoption-eligibility`。
- 前端新增 `/trial`（规则试算台）与 `/confirmations`（来源确认单台账）两个页面，
  修正建议页每行提供「校验送审资格」，工作台顶部可切换当前操作法务
  （`localStorage.workbench-actor`，动作请求带 `operator` 上下文）。

验收场景的自动化回归见 `backend/tests/test_risk_source_confirmation.py`
（7 个用例，覆盖双来源核对、试算预测边界、启用前后旧试算修订均被拒、
重新核验→登记→采纳→审批→签章全链路、内审角色资格、扫描自动出单）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
