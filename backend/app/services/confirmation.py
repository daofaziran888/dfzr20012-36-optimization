"""风险来源确认单：规则选择与风险登记共用的唯一资格核验台账。

同一条业务规则编号（例如 ``vR014`` / 引擎 ``R014``）可以同时存在两个来源：

* 内置规则：``app.services.rule_engine.RULES`` 中的 ``R014``，系统导入即正式有效，
  来源定位 ``builtin:R014``；
* 法务规则：``rule_set`` 模块中法务录入的草案（如 ``RULE-0006``，生效版本 ``vR014``，
  状态草稿），启用后才成为法务正式来源，来源定位 ``rule_set:6``。

一份确认单记录一次命中实际使用的来源、生效范围、命中依据和**冻结的资格快照**。
风险登记（``RiskEntryService``）与建议采纳（``ReplacementService``）都必须调用
:meth:`RiskSourceConfirmationService.verify_credential` 这同一套判断：

* 试算确认单（``scene=trial`` / 资格 ``仅试算预测``）只用于预览依据，永远不能进入
  正式登记或被采纳送审；即使草案事后被启用，旧确认单的冻结判定也不会被追认；
* 只有从旧试算页面明确发起「按正式来源重新核验」产生的新确认单
  （``scene=reverify`` / ``重新核验正式`` / ``可正式登记``），或正式扫描自动出具的
  确认单，才是可送审的正式凭据；
* 采纳建议时会独立重新校验来源当前是否仍正式有效，草稿上的「试用可用」标记或
  事后启用都不能替代确认单本身的正式凭据。
"""
from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from app.services.base import BaseModuleService
from app.services.rule_engine import RULES, match_rule
from app.store import store

# 确认单的正式状态：只有这些状态 + 可正式登记判定才允许登记/采纳。
FORMAL_VERDICT = "可正式登记"
TRIAL_VERDICT = "仅试算预测"
INVALID_VERDICT = "资格失效"
FORMAL_SHEET_STATES = {"正式确认", "重新核验正式"}
TRIAL_SHEET_STATE = "试算确认"
WITHDRAWN_SHEET_STATE = "已撤回"

AUDIT_ROLE_KEYWORDS = ("内审", "内部审计", "审计", "audit")

# 示例条款（第8条 赔偿范围）：与种子中的旧试算、R014 双来源场景对应。
SAMPLE_COMPENSATION_CLAUSE = (
    "第8条 赔偿范围：因乙方违约导致甲方损失的赔偿范围在本合同中未作明确规定，"
    "双方同意按实际发生的损失计算。"
)


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normalize_engine_id(version: str | None) -> str | None:
    """把 ``vR014`` / ``R014`` / ``014`` 这类版本编号归一为引擎规则 ID ``R014``。"""
    if not version:
        return None
    match = re.search(r"[Rr]?0*(\d{1,3})\s*$", str(version).strip())
    if not match:
        return None
    return f"R{int(match.group(1)):03d}"


def derive_keywords(text: str) -> list[str]:
    """从法务规则的「触发条件」文本中抽取可用于试算匹配的关键词。"""
    if not text:
        return []
    parts = re.split(r"[、，,；;。/\s]+", str(text))
    keywords: list[str] = []
    for part in parts:
        part = part.strip()
        if 2 <= len(part) <= 12 and part not in keywords:
            keywords.append(part)
    return keywords[:8]


class RiskSourceConfirmationService(BaseModuleService):
    MODULE = "risk_confirmation"
    ENTITY = "风险来源确认单"
    LIST_FIELDS = [
        "确认单号", "场景", "规则名称", "同源编号", "来源类型", "实际规则",
        "生效范围", "资格判定", "确认状态", "申请人", "复核人", "复核结论",
        "关联风险", "关联建议", "命中依据", "备注说明",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["试算确认", "正式确认", "重新核验正式", "已撤回"]
    ACTION_RULES = {"撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------
    # 规则来源注册表：把内置规则与法务规则按同一业务编号对齐
    # ------------------------------------------------------------------
    def source_registry(self) -> dict[str, Any]:
        """返回按同源编号分组的全部规则来源，以及两处状态是否一致的核对结果。"""
        legal_rows = store.rows("rule_set")
        groups: list[dict[str, Any]] = []
        indexed_legal: dict[str, list[dict[str, Any]]] = {}
        standalone: list[dict[str, Any]] = []

        for row in legal_rows:
            engine_id = row.get("_engine_rule_id") or normalize_engine_id(row.get("生效版本"))
            # 系统导入镜像（备注带「引擎规则ID」）或种子中显式标注「内置规则」的台账行，
            # 都是内置规则在 rule_set 模块的镜像，而非法务新录来源。
            is_mirror = (
                "引擎规则ID" in str(row.get("备注说明", ""))
                or str(row.get("规则来源", "")).strip() == "内置规则"
            )
            source = self._legal_source(row, engine_id, is_mirror)
            if engine_id:
                indexed_legal.setdefault(engine_id, []).append(source)
            else:
                standalone.append(source)

        engine_by_id = {rule["id"]: rule for rule in RULES}
        for engine_id, engine_rule in engine_by_id.items():
            builtin = self._builtin_source(engine_rule)
            legal_sources = indexed_legal.get(engine_id, [])
            business_number = engine_id
            version_label = f"v{engine_id}"
            groups.append(self._build_group(
                business_number=business_number,
                version_label=version_label,
                rule_name=engine_rule["name"],
                builtin=builtin,
                legal_sources=legal_sources,
            ))

        for source in standalone:
            groups.append(self._build_group(
                business_number=f"LEGAL-{source['rule_set_id']}",
                version_label=str(source.get("version") or ""),
                rule_name=source["rule_name"],
                builtin=None,
                legal_sources=[source],
            ))

        dual_count = sum(1 for g in groups if g["builtin"] and g["legal_sources"])
        pending_draft = sum(
            1 for g in groups for s in g["legal_sources"]
            if s["kind"] == "legal" and not s["formally_effective"]
        )
        return {
            "generated_at": now_text(),
            "groups": groups,
            "dual_source_groups": dual_count,
            "pending_legal_drafts": pending_draft,
        }

    def _builtin_source(self, engine_rule: dict[str, Any]) -> dict[str, Any]:
        effective = bool(engine_rule.get("enabled", True))
        return {
            "ref": f"builtin:{engine_rule['id']}",
            "kind": "builtin",
            "source_type": "内置规则",
            "rule_name": engine_rule["name"],
            "shared_number": engine_rule["id"],
            "version": f"v{engine_rule['id']}",
            "rule_code": f"RULE-{engine_rule['id'][1:]}",
            "rule_set_id": None,
            "status": "已确认" if effective else "已停用",
            "formally_effective": effective,
            "trial_usable": True,
            "effective_scope": f"{engine_rule.get('category', '责任条款')}；系统内置来源，全部合同持续有效",
            "label": f"内置规则 {engine_rule['id']}《{engine_rule['name']}》（v{engine_rule['id']}）",
            "matcher": engine_rule,
        }

    def _legal_source(self, row: dict[str, Any], engine_id: str | None, is_mirror: bool) -> dict[str, Any]:
        status = str(row.get("status", "草稿"))
        effective = status == "已确认"
        linked_engine = engine_by_id_safe(engine_id) if engine_id else None
        if is_mirror:
            source_type = "内置镜像"
            kind = "builtin_mirror"
            scope = "系统导入的内置规则镜像，随内置规则生效"
        else:
            source_type = "法务正式规则" if effective else "法务草案"
            kind = "legal"
            scope = (
                f"{row.get('适用情形', '业务条款')}；法务规则启用后在审查台正式生效"
                if effective
                else f"{row.get('适用情形', '业务条款')}；草案阶段仅可试算预览，不产生正式凭据"
            )
        matcher = linked_engine if linked_engine is not None else {
            "id": engine_id or f"LEGAL-{row.get('id')}",
            "name": row.get("规则名称", ""),
            "keywords": derive_keywords(str(row.get("触发条件", ""))),
            "patterns": [],
            "risk_level": "高风险" if "高" in str(row.get("备注说明", "")) else "中风险",
            "category": row.get("适用情形", ""),
            "suggestion": row.get("建议方案", ""),
            "resolution": row.get("建议方案", ""),
        }
        return {
            "ref": f"rule_set:{row['id']}",
            "kind": kind,
            "source_type": source_type,
            "rule_name": row.get("规则名称", ""),
            "shared_number": engine_id or f"LEGAL-{row['id']}",
            "version": row.get("生效版本", ""),
            "rule_code": row.get("登记编号", ""),
            "rule_set_id": row["id"],
            "status": status,
            "formally_effective": effective,
            "trial_usable": bool(row.get("试用可用", False)) or status in ("草稿", "待确认"),
            "usable_marker": bool(row.get("试用可用", False)),
            "effective_scope": scope,
            "label": f"审查规则 {row.get('登记编号')}《{row.get('规则名称')}》"
                     f"（生效版本 {row.get('生效版本', '')}，状态：{status}）",
            "trigger_text": row.get("触发条件", ""),
            "suggestion": row.get("建议方案", ""),
            "matcher": matcher,
        }

    def _build_group(
        self,
        *,
        business_number: str,
        version_label: str,
        rule_name: str,
        builtin: dict[str, Any] | None,
        legal_sources: list[dict[str, Any]],
    ) -> dict[str, Any]:
        legal_real = [s for s in legal_sources if s["kind"] == "legal"]
        mirror = [s for s in legal_sources if s["kind"] == "builtin_mirror"]
        all_sources = ([builtin] if builtin else []) + legal_real + mirror
        formal_sources = [s for s in all_sources if s["formally_effective"]]
        draft_sources = [s for s in legal_real if not s["formally_effective"]]
        if builtin and legal_real:
            if draft_sources:
                consistency = "双来源并存：内置来源有效，法务草案待启用"
                consistent = False
            elif legal_real and all(s["formally_effective"] for s in legal_real):
                consistency = "双来源均已正式生效（同一编号两个正式来源，以确认单记录为准）"
                consistent = True
            else:
                consistency = "双来源并存，法务来源状态异常"
                consistent = False
        elif builtin:
            consistency = "仅内置正式来源"
            consistent = True
        else:
            consistency = "仅法务来源" + ("（草案）" if draft_sources else "（已正式）")
            consistent = not draft_sources
        return {
            "shared_number": business_number,
            "version_label": version_label,
            "rule_name": rule_name,
            "consistent": consistent,
            "consistency": consistency,
            "sources": all_sources,
            "builtin": builtin,
            "legal_sources": legal_real,
            "mirror_sources": mirror,
            "formal_source_refs": [s["ref"] for s in formal_sources],
            "draft_source_refs": [s["ref"] for s in draft_sources],
        }

    def resolve_source(self, ref: str | None) -> dict[str, Any] | None:
        """按 ``builtin:R014`` / ``rule_set:6`` / ``R014`` / ``RULE-0006`` 解析来源。"""
        if not ref:
            return None
        ref = str(ref).strip()
        registry = self.source_registry()
        for group in registry["groups"]:
            for source in group["sources"]:
                if source["ref"] == ref:
                    return source
            if ref == group["shared_number"] and group["builtin"]:
                return group["builtin"]
        if ref.upper().startswith("RULE-"):
            for row in store.rows("rule_set"):
                if str(row.get("登记编号")) == ref.upper():
                    engine_id = row.get("_engine_rule_id") or normalize_engine_id(row.get("生效版本"))
                    return self._legal_source(row, engine_id, "引擎规则ID" in str(row.get("备注说明", "")))
        if re.fullmatch(r"R\d{3}", ref.upper()):
            rule = next((r for r in RULES if r["id"] == ref.upper()), None)
            return self._builtin_source(rule) if rule else None
        return None

    def match_source(self, source: dict[str, Any], clause_text: str) -> list[dict[str, Any]]:
        """用指定来源自身的匹配器试算条款，返回带源标记的命中依据。"""
        matcher = source.get("matcher") or {}
        finding = match_rule(matcher, clause_text)
        if finding is None:
            return []
        finding["source_ref"] = source["ref"]
        finding["source_label"] = source["label"]
        finding["source_type"] = source["source_type"]
        finding["shared_number"] = source["shared_number"]
        finding["basis_text"] = self._basis_text(finding)
        return [finding]

    @staticmethod
    def _basis_text(finding: dict[str, Any]) -> str:
        parts = []
        if finding.get("matched_keywords"):
            parts.append("命中关键词：" + "、".join(finding["matched_keywords"]))
        if finding.get("matched_patterns"):
            parts.append("命中模式：" + "；".join(finding["matched_patterns"]))
        if finding.get("matched_excerpts"):
            parts.append("命中片段：" + " / ".join(finding["matched_excerpts"]))
        return "；".join(parts)

    # ------------------------------------------------------------------
    # 确认单出具
    # ------------------------------------------------------------------
    def _next_code(self, prefix: str) -> tuple[int, str]:
        rows = store.rows(self.MODULE)
        next_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        return next_id, f"{prefix}-{next_id:04d}"

    def issue_sheet(
        self,
        *,
        scene: str,
        source: dict[str, Any],
        finding: dict[str, Any] | None,
        clause_text: str,
        operator: str,
        trial_id: int | None = None,
        trial_code: str = "",
        contract_name: str = "",
        risk_id: int | None = None,
        risk_code: str = "",
        replacement_id: int | None = None,
        replacement_code: str = "",
        reverify_of_id: int | None = None,
        issued_at: str | None = None,
    ) -> dict[str, Any]:
        """出具一份风险来源确认单。调用方必须不在其他模块的 edit 事务内。"""
        decided_at = issued_at or now_text()
        is_trial_scene = scene == "trial"
        if scene == "reverify":
            verdict, state, kind = FORMAL_VERDICT, "重新核验正式", "reverify"
        elif scene == "formal_scan":
            verdict, state, kind = FORMAL_VERDICT, "正式确认", "formal"
        else:
            verdict, state, kind = TRIAL_VERDICT, TRIAL_SHEET_STATE, "trial"

        sheet_id, code = self._next_code("RSC")
        basis = self._basis_payload(finding, clause_text, source)
        rule_name = (finding or {}).get("rule_name") or source.get("rule_name", "")
        risk_level = (finding or {}).get("risk_level") or "高风险"
        events = [
            {"at": decided_at, "type": f"{kind}_issued", "operator": operator or "系统",
             "detail": f"按{source['source_type']}「{source['label']}」出具确认单，资格判定：{verdict}"}
        ]
        if reverify_of_id is not None:
            events.append({"at": decided_at, "type": "reverify_apply", "operator": operator or "法务",
                           "detail": f"从旧试算确认单 #{reverify_of_id} 明确申请按正式来源重新核验"})

        sheet = {
            "id": sheet_id,
            "status": state,
            "pending": state not in FORMAL_SHEET_STATES,
            "abnormal": risk_level == "高风险" and verdict != FORMAL_VERDICT,
            "确认单号": code,
            "场景": {"trial": "规则试算", "formal_scan": "正式扫描", "reverify": "正式重新核验"}.get(scene, scene),
            "规则名称": rule_name,
            "同源编号": f"{source.get('shared_number', '')}/{source.get('version', '')}".strip("/"),
            "来源类型": source["source_type"],
            "实际规则": source["label"],
            "生效范围": source["effective_scope"],
            "资格判定": verdict,
            "确认状态": state,
            "命中依据": basis["basis_text"],
            "条款摘录": basis["clause_excerpt"],
            "合同名称": contract_name or "—",
            "申请人": operator or "系统自动",
            "复核人": "",
            "复核角色": "",
            "复核结论": "",
            "复核意见": "",
            "复核时间": "",
            "关联风险": risk_code,
            "关联建议": replacement_code,
            "备注说明": (
                "试算预测：依据可预览，但不进入正式登记与修订送审"
                if is_trial_scene
                else "正式资格凭据：风险登记与建议采纳共用本确认单的资格判断"
            ),
            "_kind": kind,
            "_scene": scene,
            "_source_ref": source["ref"],
            "_engine_rule_id": source.get("shared_number") if str(source.get("shared_number", "")).startswith("R") else None,
            "_rule_set_id": source.get("rule_set_id"),
            "_trial_id": trial_id,
            "_trial_code": trial_code,
            "_reverify_of": reverify_of_id,
            "_risk_id": risk_id,
            "_replacement_id": replacement_id,
            "_risk_level": risk_level,
            "_resolution": (finding or {}).get("resolution") or source.get("suggestion", ""),
            "_basis": basis,
            "_snapshot": {
                "source_ref": source["ref"],
                "source_type": source["source_type"],
                "source_status": source["status"],
                "source_formally_effective": bool(source["formally_effective"]),
                "usable_marker": bool(source.get("usable_marker")),
                "shared_number": source.get("shared_number"),
                "version": source.get("version"),
                "decided_at": decided_at,
                "operator": operator or "系统",
                "eligible": verdict == FORMAL_VERDICT,
                "frozen": True,
            },
            "_events": events,
            "created_at": decided_at,
        }
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            rows.append(sheet)
        return sheet

    def _basis_payload(self, finding: dict[str, Any] | None, clause_text: str, source: dict[str, Any]) -> dict[str, Any]:
        excerpt = ""
        if finding and finding.get("matched_excerpts"):
            excerpt = " / ".join(finding["matched_excerpts"][:2])
        elif clause_text:
            excerpt = clause_text[:120]
        return {
            "clause_text": clause_text,
            "clause_excerpt": excerpt,
            "matched_keywords": (finding or {}).get("matched_keywords", []),
            "matched_patterns": (finding or {}).get("matched_patterns", []),
            "matched_excerpts": (finding or {}).get("matched_excerpts", []),
            "basis_text": self._basis_text(finding) if finding else f"来源触发条件：{source.get('trigger_text', '')}",
            "suggestion": (finding or {}).get("suggestion") or source.get("suggestion", ""),
            "resolution": (finding or {}).get("resolution") or source.get("suggestion", ""),
            "risk_level": (finding or {}).get("risk_level"),
            "hit_level": (finding or {}).get("hit_level"),
        }

    def issue_scan_confirmations(
        self,
        *,
        contract_name: str,
        scan_id: int,
        findings: list[dict[str, Any]],
        risks: list[dict[str, Any]],
        clause_text: str,
    ) -> list[dict[str, Any]]:
        """正式扫描链路：为每项命中的内置正式规则出具正式确认单并回填风险记录。"""
        sheets: list[dict[str, Any]] = []
        with store.edit(self.MODULE):
            sheet_rows = store.rows(self.MODULE)
            next_id = max((int(r.get("id", 0)) for r in sheet_rows), default=0)
            for finding, risk in zip(findings, risks):
                next_id += 1
                code = f"RSC-{next_id:04d}"
                source = self.resolve_source(f"builtin:{finding['rule_id']}") or {
                    "ref": f"builtin:{finding['rule_id']}",
                    "source_type": "内置规则",
                    "label": f"内置规则 {finding['rule_id']}《{finding['rule_name']}》",
                    "shared_number": finding["rule_id"],
                    "version": f"v{finding['rule_id']}",
                    "status": "已确认",
                    "formally_effective": True,
                    "effective_scope": f"{finding.get('risk_category', '')}；全部合同",
                    "usable_marker": False,
                }
                basis = self._basis_payload(finding, clause_text, source)
                sheet = {
                    "id": next_id,
                    "status": "正式确认",
                    "pending": False,
                    "abnormal": finding.get("risk_level") == "高风险",
                    "确认单号": code,
                    "场景": "正式扫描",
                    "规则名称": finding["rule_name"],
                    "同源编号": f"{finding['rule_id']}/v{finding['rule_id']}",
                    "来源类型": "内置规则",
                    "实际规则": source["label"],
                    "生效范围": source["effective_scope"],
                    "资格判定": FORMAL_VERDICT,
                    "确认状态": "正式确认",
                    "命中依据": basis["basis_text"],
                    "条款摘录": basis["clause_excerpt"],
                    "合同名称": contract_name,
                    "申请人": "系统自动",
                    "复核人": "", "复核角色": "", "复核结论": "", "复核意见": "", "复核时间": "",
                    "关联风险": risk.get("登记编号", ""),
                    "关联建议": "",
                    "备注说明": f"扫描报告 scan-{scan_id} 命中后自动出具的正式来源凭据",
                    "_kind": "formal", "_scene": "formal_scan",
                    "_source_ref": source["ref"], "_engine_rule_id": finding["rule_id"],
                    "_rule_set_id": None, "_trial_id": None, "_trial_code": "",
                    "_reverify_of": None, "_risk_id": risk.get("id"), "_replacement_id": None,
                    "_risk_level": finding.get("risk_level"),
                    "_resolution": finding.get("resolution", ""), "_basis": basis,
                    "_snapshot": {
                        "source_ref": source["ref"], "source_type": "内置规则",
                        "source_status": "已确认", "source_formally_effective": True,
                        "usable_marker": False, "shared_number": finding["rule_id"],
                        "version": f"v{finding['rule_id']}", "decided_at": now_text(),
                        "operator": "系统自动", "eligible": True, "frozen": True,
                    },
                    "_events": [{"at": now_text(), "type": "formal_scan_issued",
                                 "operator": "系统自动", "detail": f"扫描 {contract_name} 命中 {finding['rule_id']}，自动出具正式确认单"}],
                    "created_at": now_text(),
                }
                sheet_rows.append(sheet)
                sheets.append(sheet)

        # 回填风险记录与确认单的双向关联
        with store.edit("risk_entry"):
            risk_rows = store.rows("risk_entry")
            for risk, sheet in zip(risks, sheets):
                target = next((r for r in risk_rows if r.get("id") == risk.get("id")), None)
                if target is not None:
                    target["_confirmation_id"] = sheet["id"]
                    target["来源确认单"] = f"{sheet['确认单号']}（可正式登记）"
                    target["_credential_state"] = "formal"
        return sheets

    # ------------------------------------------------------------------
    # 同一套资格判断：风险登记与建议采纳共用
    # ------------------------------------------------------------------
    def get_sheet(self, sheet_id: int | dict[str, Any] | None) -> dict[str, Any] | None:
        if isinstance(sheet_id, dict):
            return sheet_id
        if sheet_id is None:
            return None
        return store.find(self.MODULE, int(sheet_id))

    def verify_credential(
        self,
        sheet_id: int | dict[str, Any] | None,
        *,
        purpose: str = "登记",
    ) -> tuple[bool, str, dict[str, Any]]:
        """风险登记 / 建议采纳唯一的资格核验入口。

        判定分两层：确认单本身必须是正式凭据（冻结判定），且其引用的来源
        当前仍正式有效（采纳时的独立复核）。任何一层不满足都拒绝。
        """
        sheet = self.get_sheet(sheet_id)
        if sheet is None:
            return False, (
                f"缺少风险来源确认单：{purpose}必须基于一份风险来源确认单，"
                "请先通过条款扫描或规则试算→正式重新核验取得确认单"
            ), {"eligible": False, "reason": "missing_sheet"}

        code = sheet.get("确认单号", f"#{sheet.get('id')}")
        verdict = sheet.get("资格判定", "")
        state = sheet.get("确认状态", sheet.get("status", ""))
        if verdict != FORMAL_VERDICT or state not in FORMAL_SHEET_STATES:
            return False, (
                f"确认单 {code} 当前为「{state}·{verdict}」，只覆盖试算预测依据，"
                "不是可送审的正式凭据，不能用于正式登记或采纳修订。"
                "请法务在审查规则中启用对应草案后，从旧试算页面明确申请"
                "「按正式来源重新核验」，凭新的正式确认单继续办理。"
            ), {
                "eligible": False, "reason": "trial_only_sheet",
                "sheet_code": code, "sheet_state": state, "verdict": verdict,
            }

        # 独立校验来源当前是否仍有正式生效凭据（草稿「试用可用」标记不算数）。
        source_ref = sheet.get("_source_ref") or sheet.get("来源定位")
        source = self.resolve_source(source_ref) if source_ref else None
        if source is None:
            return False, f"确认单 {code} 引用的规则来源（{source_ref}）已不存在，无法核验正式凭据。", {
                "eligible": False, "reason": "source_missing", "sheet_code": code,
            }
        if not source.get("formally_effective"):
            marker = "（草稿上的「试用可用」标记不能替代正式启用）" if source.get("usable_marker") else ""
            return False, (
                f"确认单 {code} 引用的{source['source_type']}「{source['label']}」"
                f"当前状态为「{source['status']}」，不在正式生效范围{marker}，"
                f"不具备可送审的正式凭据，{purpose}被拒绝。"
            ), {
                "eligible": False, "reason": "source_not_effective",
                "sheet_code": code, "source_ref": source_ref, "source_status": source["status"],
            }

        return True, (
            f"资格核验通过：{code} 为{state}正式凭据，实际规则为{source['label']}，"
            f"生效范围：{source['effective_scope']}"
        ), {
            "eligible": True, "reason": "ok", "sheet_code": code,
            "sheet_state": state, "source_ref": source_ref,
            "source_status": source["status"], "source_label": source["label"],
            "effective_scope": source["effective_scope"],
        }

    def sheet_for_risk(self, risk: dict[str, Any]) -> dict[str, Any] | None:
        sheet = self.get_sheet(risk.get("_confirmation_id"))
        if sheet is not None:
            return sheet
        code = str(risk.get("来源确认单", "")).split("（")[0].strip()
        if code:
            return next((r for r in store.rows(self.MODULE) if r.get("确认单号") == code), None)
        return None

    def sheet_for_replacement(self, replacement: dict[str, Any]) -> dict[str, Any] | None:
        sheet = self.get_sheet(replacement.get("_confirmation_id"))
        if sheet is not None:
            return sheet
        risk_id = replacement.get("_risk_id")
        if risk_id is not None:
            risk = store.find("risk_entry", int(risk_id))
            if risk is not None:
                return self.sheet_for_risk(risk)
        code = str(replacement.get("来源确认单", "")).split("（")[0].strip()
        if code:
            return next((r for r in store.rows(self.MODULE) if r.get("确认单号") == code), None)
        return None

    def adoption_eligibility(self, replacement: dict[str, Any] | int) -> dict[str, Any]:
        if isinstance(replacement, int):
            replacement = store.find("replacement", replacement) or {}
        sheet = self.sheet_for_replacement(replacement)
        ok, message, verdict = self.verify_credential(sheet, purpose="采纳建议/送审")
        return {
            "ok": ok,
            "eligible": ok,
            "message": message,
            "sheet": sheet,
            "verdict": verdict,
            "replacement_code": replacement.get("登记编号", ""),
            "trial_only": bool(replacement.get("_trial_only")) or (
                sheet is not None and sheet.get("_kind") == "trial"
            ),
        }

    # ------------------------------------------------------------------
    # 内审复核：有资格的内审可以复核试算与正式两类结果
    # ------------------------------------------------------------------
    def audit_review(
        self,
        sheet_id: int,
        reviewer: str,
        role: str,
        opinion: str,
        decision: str = "复核通过",
    ) -> tuple[dict[str, Any] | None, str]:
        reviewer = (reviewer or "").strip()
        role = (role or "").strip()
        if not reviewer:
            return None, "请填写复核内审人员姓名"
        if not any(keyword.lower() in role.lower() for keyword in AUDIT_ROLE_KEYWORDS):
            return None, (
                f"复核人「{reviewer}」的角色「{role or '未填写'}」没有内审复核资格；"
                "只有内部审计（内审）角色可以复核风险来源确认结果"
            )
        if decision not in ("复核通过", "复核驳回"):
            decision = "复核通过"
        with store.edit(self.MODULE):
            sheet = store.find(self.MODULE, int(sheet_id))
            if sheet is None:
                return None, f"风险来源确认单 {sheet_id} 不存在"
            sheet["复核人"] = reviewer
            sheet["复核角色"] = role
            sheet["复核结论"] = decision
            sheet["复核意见"] = opinion or ("依据与规则来源一致，准予复核" if decision == "复核通过" else "依据不足，驳回")
            sheet["复核时间"] = now_text()
            sheet.setdefault("_events", []).append({
                "at": sheet["复核时间"], "type": "audit_review", "operator": reviewer,
                "detail": f"内审（{role}）{decision}：{sheet['复核意见']}",
            })
        return sheet, f"内审复核已记录：{sheet.get('确认单号')} {decision}（复核人 {reviewer}）"

    # ------------------------------------------------------------------
    # 旧试算页面 → 按正式来源重新核验
    # ------------------------------------------------------------------
    def reverify(
        self,
        sheet_id: int,
        operator: str,
        source_ref: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """对旧试算确认单发起正式重新核验，出具一份新的正式确认单。

        旧确认单的冻结判定保持不变；即使其引用的草案现在已启用，也必须通过
        本流程显式申请，新确认单才是正式凭据。
        """
        old = store.find(self.MODULE, int(sheet_id))
        if old is None:
            return None, f"旧试算确认单 {sheet_id} 不存在"
        if old.get("_kind") in FORMAL_SHEET_STATES or old.get("资格判定") == FORMAL_VERDICT:
            return None, f"确认单 {old.get('确认单号')} 已是正式凭据，无需重新核验"

        target_ref = source_ref or old.get("_source_ref")
        source = self.resolve_source(target_ref) if target_ref else None
        if source is None:
            return None, f"找不到旧确认单引用的规则来源（{target_ref}），无法按正式来源重新核验"
        if not source.get("formally_effective"):
            return None, (
                f"拟按正式来源重新核验，但{source['source_type']}「{source['label']}」"
                f"当前状态仍是「{source['status']}」，尚未正式启用。"
                "请先在「审查规则」中启用该草案，再回到旧试算页面提交正式重新核验申请。"
            )

        basis = old.get("_basis") or {}
        clause_text = basis.get("clause_text") or ""
        finding = None
        if clause_text:
            matches = self.match_source(source, clause_text)
            finding = matches[0] if matches else None
        if finding is None:
            # 用旧单冻结的命中依据重建，保证同一命中可复核。
            finding = {
                "rule_id": source.get("shared_number"),
                "rule_name": old.get("规则名称", source.get("rule_name", "")),
                "risk_level": old.get("_risk_level", "高风险"),
                "matched_keywords": basis.get("matched_keywords", []),
                "matched_patterns": basis.get("matched_patterns", []),
                "matched_excerpts": basis.get("matched_excerpts", []) or ([old.get("条款摘录", "")] if old.get("条款摘录") else []),
                "suggestion": basis.get("suggestion", source.get("suggestion", "")),
                "resolution": basis.get("resolution", source.get("suggestion", "")),
                "hit_level": "reverify",
                "basis_text": old.get("命中依据", ""),
            }

        new_sheet = self.issue_sheet(
            scene="reverify",
            source=source,
            finding=finding,
            clause_text=clause_text or str(old.get("条款摘录", "")),
            operator=operator or old.get("申请人", "法务"),
            trial_id=old.get("_trial_id"),
            trial_code=old.get("_trial_code", ""),
            contract_name=old.get("合同名称", ""),
            reverify_of_id=old["id"],
        )

        # 留痕：旧单记录被重新核验，但资格判定保持「仅试算预测」不变。
        with store.edit(self.MODULE):
            old_row = store.find(self.MODULE, old["id"])
            old_row.setdefault("_events", []).append({
                "at": now_text(), "type": "reverify_result", "operator": operator or "法务",
                "detail": f"已按正式来源 {source['ref']} 重新核验，新确认单 {new_sheet['确认单号']}；"
                          f"本旧单仍为试算预测凭据，不追溯升级",
            })
            old_row["_reverified_by"] = new_sheet["id"]

        if old.get("_trial_id"):
            with store.edit("rule_trial"):
                trial = store.find("rule_trial", int(old["_trial_id"]))
                if trial is not None:
                    trial["状态标记"] = "已按正式来源重新核验"
                    trial["_reverify_sheet_id"] = new_sheet["id"]
                    trial["_reverify_code"] = new_sheet["确认单号"]
                    trial["重新核验人"] = operator or "法务"
                    trial["重新核验时间"] = now_text()
        return new_sheet, (
            f"已按正式来源「{source['label']}」完成重新核验，出具正式确认单 {new_sheet['确认单号']}，"
            "现在可以凭该确认单继续登记风险"
        )

    # ------------------------------------------------------------------
    # 凭正式确认单继续登记风险
    # ------------------------------------------------------------------
    def register_risk_from_sheet(
        self,
        sheet_id: int,
        operator: str,
        contract_name: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        sheet = store.find(self.MODULE, int(sheet_id))
        if sheet is None:
            return None, f"风险来源确认单 {sheet_id} 不存在"
        ok, message, _ = self.verify_credential(sheet, purpose="风险登记")
        if not ok:
            return None, message
        if sheet.get("_risk_id"):
            existing = store.find("risk_entry", int(sheet["_risk_id"]))
            if existing is not None:
                return existing, f"确认单 {sheet['确认单号']} 已登记风险 {existing.get('登记编号')}，无需重复登记"

        risk_level = sheet.get("_risk_level") or (
            "高风险" if "高" in str(sheet.get("命中依据", "")) else "中风险"
        )
        with store.edit("risk_entry"):
            rows = store.rows("risk_entry")
            risk_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            risk_code = f"RISK-{risk_id:04d}"
            risk = {
                "id": risk_id,
                "status": "草稿",
                "pending": True,
                "abnormal": risk_level == "高风险",
                "风险类型": sheet.get("规则名称", "来源规则命中风险"),
                "涉及条款": contract_name or sheet.get("合同名称") or f"确认单{sheet['确认单号']}对应条款",
                "严重程度": risk_level,
                "处置状态": "待处置",
                "登记编号": risk_code,
                "负责人": operator or sheet.get("申请人", "法务"),
                "生效版本": sheet.get("同源编号", ""),
                "备注说明": f"凭风险来源确认单 {sheet['确认单号']} 登记；实际规则：{sheet.get('实际规则', '')}",
                "来源确认单": f"{sheet['确认单号']}（可正式登记）",
                "_confirmation_id": sheet["id"],
                "_confirmation_code": sheet["确认单号"],
                "_credential_state": "formal",
                "_source_ref": sheet.get("_source_ref"),
                "_rule_id": sheet.get("_engine_rule_id"),
                "_resolution": sheet.get("_resolution", ""),
                "_reverify_of": sheet.get("_reverify_of"),
            }
            rows.append(risk)

        with store.edit(self.MODULE):
            target = store.find(self.MODULE, sheet["id"])
            target["_risk_id"] = risk_id
            target["关联风险"] = risk_code
            target.setdefault("_events", []).append({
                "at": now_text(), "type": "risk_registered", "operator": operator or "法务",
                "detail": f"凭正式确认单登记风险 {risk_code}",
            })
        return risk, f"已凭 {sheet['确认单号']} 创建风险登记单 {risk_code}（草稿），可执行「登记风险」提交确认"

    # ------------------------------------------------------------------
    # 由旧试算确认单生成「仅试算」修订草稿（供建议页资格核对）
    # ------------------------------------------------------------------
    def create_trial_revision(self, sheet_id: int, operator: str) -> tuple[dict[str, Any] | None, str]:
        sheet = store.find(self.MODULE, int(sheet_id))
        if sheet is None:
            return None, f"风险来源确认单 {sheet_id} 不存在"
        if sheet.get("_kind") != "trial":
            return None, "只有旧试算确认单才需要生成试算修订；正式确认单请在风险登记时自动生成修正建议"
        if sheet.get("_replacement_id"):
            existing = store.find("replacement", int(sheet["_replacement_id"]))
            if existing is not None:
                return existing, f"该旧试算确认单已生成试算修订 {existing.get('登记编号')}"

        with store.edit("replacement"):
            rows = store.rows("replacement")
            repl_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            repl_code = f"REPL-{repl_id:04d}"
            basis = sheet.get("_basis") or {}
            repl = {
                "id": repl_id,
                "status": "草稿",
                "pending": True,
                "abnormal": sheet.get("_risk_level") == "高风险",
                "原文摘录": str(sheet.get("条款摘录") or sheet.get("规则名称", ""))[:200],
                "风险说明": (
                    f"【试算预测·未正式核验】风险类型：{sheet.get('规则名称')}，"
                    f"严重程度：{sheet.get('_risk_level', '高风险')}；依据仅来自旧试算确认单 {sheet['确认单号']}"
                ),
                "修正方案": sheet.get("_resolution") or basis.get("resolution") or "请根据试算依据调整相关条款",
                "增补条款": "",
                "登记编号": repl_code,
                "负责人": operator or sheet.get("申请人", "张法务"),
                "生效版本": sheet.get("同源编号", ""),
                "来源确认单": f"{sheet['确认单号']}（仅试算预测）",
                "备注说明": (
                    f"由旧试算确认单 {sheet['确认单号']} 生成的试算修订，"
                    "未经按正式来源重新核验，不具备送审资格；采纳时将被独立资格校验拦截"
                ),
                "_risk_id": None,
                "_confirmation_id": sheet["id"],
                "_confirmation_code": sheet["确认单号"],
                "_trial_only": True,
                "_credential_state": "trial_only",
                "_source_ref": sheet.get("_source_ref"),
            }
            rows.append(repl)

        with store.edit(self.MODULE):
            target = store.find(self.MODULE, sheet["id"])
            target["_replacement_id"] = repl_id
            target["关联建议"] = repl_code
            target.setdefault("_events", []).append({
                "at": now_text(), "type": "trial_revision_created", "operator": operator or "法务",
                "detail": f"生成仅试算修订 {repl_code}（不会进入正式修订流程）",
            })
        return repl, f"已生成试算修订草稿 {repl_code}，它只绑定旧试算确认单 {sheet['确认单号']}，采纳时无正式送审资格"

    def record_source_enabled(self, rule_row: dict[str, Any], operator: str) -> None:
        """法务启用草案后，给引用该来源的确认单留痕；不改变任何旧单的资格判定。"""
        ref = f"rule_set:{rule_row.get('id')}"
        with store.edit(self.MODULE):
            for sheet in store.rows(self.MODULE):
                if sheet.get("_source_ref") == ref:
                    sheet.setdefault("_events", []).append({
                        "at": now_text(), "type": "source_enabled",
                        "operator": operator or rule_row.get("负责人", "法务"),
                        "detail": f"规则来源 {rule_row.get('登记编号')} 已启用为「{rule_row.get('status')}」；"
                                  "历史确认单资格判定保持出具时的冻结结论，不自动升级",
                    })


def engine_by_id_safe(engine_id: str | None) -> dict[str, Any] | None:
    if not engine_id:
        return None
    return next((rule for rule in RULES if rule["id"] == engine_id), None)
