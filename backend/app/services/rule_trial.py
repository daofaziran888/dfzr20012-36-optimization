"""规则试算领域服务：法务可对草案来源（或内置来源）做条款试算并预览命中依据。

试算只产生「试算记录 + 风险来源确认单（仅试算预测）」，不写正式 risk_entry、
不生成正式修正建议；试算依据（关键词、模式、片段）完整保留，供内审复核。
旧试算页面上的「按正式来源重新核验」由 RiskSourceConfirmationService.reverify 办理。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.confirmation import (
    SAMPLE_COMPENSATION_CLAUSE,
    RiskSourceConfirmationService,
    now_text,
)
from app.store import store


class RuleTrialService(BaseModuleService):
    MODULE = "rule_trial"
    ENTITY = "试算记录"
    LIST_FIELDS = [
        "试算编号", "试算规则", "规则来源", "同源编号", "试算文本", "合同名称",
        "命中数量", "命中摘要", "试算人", "试算时间", "确认单号", "状态标记", "备注说明",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["试算完成", "已申请重新核验", "已撤回"]
    ACTION_RULES = {"撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    SAMPLE_CLAUSE = SAMPLE_COMPENSATION_CLAUSE

    def run_trial(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """执行一次规则试算，落试算记录与试算确认单，返回试算记录（含命中与确认单）。"""
        confirmation_svc = RiskSourceConfirmationService()
        source_ref = str(values.get("规则来源") or values.get("source_ref") or "").strip()
        source = confirmation_svc.resolve_source(source_ref) if source_ref else None
        if source is None:
            return None, ["请选择有效的试算规则来源（内置规则或法务草案）"]

        clause_text = str(
            values.get("试算文本") or values.get("clause_text") or self.SAMPLE_CLAUSE
        ).strip()
        if not clause_text:
            return None, ["试算条款文本不能为空"]

        operator = str(values.get("试算人") or values.get("operator") or "法务").strip()
        contract_name = str(values.get("合同名称") or values.get("contract_name") or "试算条款").strip()

        findings = confirmation_svc.match_source(source, clause_text)
        summary = "、".join(
            f"{f['rule_name']}（{f['risk_level']}）" for f in findings
        ) or "未命中任何规则"

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            trial_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            trial_code = f"TRIAL-{trial_id:04d}"
            record = {
                "id": trial_id,
                "status": "试算完成",
                "pending": False,
                "abnormal": any(f.get("risk_level") == "高风险" for f in findings),
                "试算编号": trial_code,
                "试算规则": source["label"],
                "规则来源": source["ref"],
                "同源编号": f"{source.get('shared_number', '')}/{source.get('version', '')}".strip("/"),
                "试算文本": clause_text,
                "合同名称": contract_name,
                "命中数量": len(findings),
                "命中摘要": f"{summary}；试算结果仅为预测，不进入正式登记" if findings else summary,
                "试算人": operator,
                "试算时间": now_text(),
                "确认单号": "",
                "状态标记": "试算完成-仅预测",
                "备注说明": str(values.get("备注说明") or ""),
                "_source_ref": source["ref"],
                "_findings": findings,
                "_confirmation_ids": [],
                "_confirmation_codes": [],
                "_reverify_sheet_id": None,
            }
            rows.append(record)

        sheets: list[dict[str, Any]] = []
        for finding in findings:
            sheet = confirmation_svc.issue_sheet(
                scene="trial",
                source=source,
                finding=finding,
                clause_text=clause_text,
                operator=operator,
                trial_id=trial_id,
                trial_code=trial_code,
                contract_name=contract_name,
            )
            sheets.append(sheet)

        # 回填试算记录与确认单的关联
        with store.edit(self.MODULE):
            target = store.find(self.MODULE, trial_id)
            target["_confirmation_ids"] = [s["id"] for s in sheets]
            target["_confirmation_codes"] = [s["确认单号"] for s in sheets]
            target["确认单号"] = "、".join(s["确认单号"] for s in sheets)
            target["状态标记"] = "试算完成-仅预测"

        result = store.find(self.MODULE, trial_id)
        result["confirmations"] = sheets
        return result, []

    # 通用登记入口改走试算编排，使 POST /api/rule_trial 与前端既有封装直接可用。
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        return self.run_trial(values)
