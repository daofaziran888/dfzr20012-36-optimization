"""风险记录领域服务：接收扫描结果、凭风险来源确认单决定登记与建议生成。

资格核验统一走 ``RiskSourceConfirmationService.verify_credential``：
风险登记与修正建议采纳使用同一份风险来源确认单、同一套判定，
试算预测确认单不能在正式登记中生成建议。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.confirmation import RiskSourceConfirmationService
from app.store import store


class RiskEntryService(BaseModuleService):
    MODULE = "risk_entry"
    ENTITY = "风险条目"
    OPERATION_TERM = "登记风险"
    LIST_FIELDS = ["风险类型", "涉及条款", "严重程度", "处置状态", "登记编号", "负责人", "生效版本", "来源确认单", "备注说明"]
    REQUIRED_FIELDS = ["风险类型", "涉及条款", "严重程度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记风险": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def query_by_contract(self, contract_name: str) -> list[dict[str, Any]]:
        """按合同名称查询关联的所有风险记录。"""
        rows = store.rows(self.MODULE)
        return [
            row for row in rows
            if contract_name in str(row.get("涉及条款", ""))
        ]

    def query_by_risk_level(self, risk_level: str) -> list[dict[str, Any]]:
        """按风险等级查询风险记录。"""
        rows = store.rows(self.MODULE)
        return [
            row for row in rows
            if row.get("严重程度") == risk_level
        ]

    def get_risk_statistics(self) -> dict[str, Any]:
        """返回风险统计汇总：按等级和处置状态分组。"""
        rows = store.rows(self.MODULE)
        by_level = {"高风险": 0, "中风险": 0, "低风险": 0}
        by_disposal: dict[str, int] = {}
        for row in rows:
            level = row.get("严重程度", "")
            if level in by_level:
                by_level[level] += 1
            disposal = row.get("处置状态", "未处置")
            by_disposal[disposal] = by_disposal.get(disposal, 0) + 1

        return {
            "total": len(rows),
            "by_level": by_level,
            "by_disposal": by_disposal,
            "pending": sum(1 for row in rows if row.get("pending")),
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """重写以支持登记前的资格核验与 edit 上下文外的跨模块建议生成。"""
        context = context or {}
        # 懒加载避免服务注册表循环导入。
        from app.services.confirmation import RiskSourceConfirmationService

        confirmation_svc = RiskSourceConfirmationService()

        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

            if action == "登记风险":
                # 允许动作上下文显式绑定一份确认单（旧试算重新核验后的继续登记）。
                confirmation_id = context.get("confirmation_id")
                if confirmation_id:
                    bound = confirmation_svc.get_sheet(int(confirmation_id))
                    if bound is None:
                        return None, f"指定的风险来源确认单 {confirmation_id} 不存在"
                    entry["_confirmation_id"] = bound["id"]
                    entry["来源确认单"] = f"{bound['确认单号']}（可正式登记）"

                sheet = confirmation_svc.sheet_for_risk(entry)
                ok, reason, verdict = confirmation_svc.verify_credential(sheet, purpose="风险登记")
                if not ok:
                    return None, reason

                # 一致性兜底：风险命中的引擎规则与确认单实际规则必须是同一编号。
                risk_rule_id = entry.get("_rule_id")
                sheet_rule_id = (sheet or {}).get("_engine_rule_id")
                if risk_rule_id and sheet_rule_id and str(risk_rule_id) != str(sheet_rule_id):
                    return None, (
                        f"风险命中规则 {risk_rule_id} 与确认单 {sheet.get('确认单号')} "
                        f"记录的实际规则 {sheet_rule_id} 不一致，禁止凭该确认单登记"
                    )
                entry["_credential_state"] = "formal"
                operator = context.get("operator") or context.get("actor")
                if operator:
                    entry["负责人"] = str(operator)

            entry, msg = self._run_action(entry_id, action)

        # 在 edit 上下文外创建跨模块记录
        if entry and action == "登记风险":
            self._create_replacement_suggestion(entry)
        return entry, msg

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        return super()._run_action(entry_id, action)

    def _create_replacement_suggestion(self, risk_entry: dict[str, Any]) -> None:
        """根据风险记录及其风险来源确认单生成修正建议（共用同一份资格凭据）。"""
        resolution = risk_entry.get("_resolution", "")
        note = risk_entry.get("备注说明", "")

        confirmation_code = ""
        confirmation_id = risk_entry.get("_confirmation_id")
        if confirmation_id:
            sheet = RiskSourceConfirmationService().get_sheet(int(confirmation_id))
            confirmation_code = sheet.get("确认单号", "") if sheet else ""

        with store.edit("replacement"):
            repl_rows = store.rows("replacement")
            max_id = max((int(row.get("id", 0)) for row in repl_rows), default=0) + 1

            repl_record = {
                "id": max_id,
                "原文摘录": str(risk_entry.get("涉及条款", "")),
                "风险说明": f"风险类型：{risk_entry.get('风险类型', '')}，严重程度：{risk_entry.get('严重程度', '')}",
                "修正方案": resolution or "请根据风险提示调整相关条款",
                "增补条款": "",
                "登记编号": f"REPL-{max_id:04d}",
                "负责人": risk_entry.get("负责人", "系统自动"),
                "生效版本": risk_entry.get("生效版本", ""),
                "来源确认单": risk_entry.get("来源确认单", ""),
                "备注说明": f"基于风险记录 {risk_entry.get('登记编号', '')} 自动生成\n{note}",
                "status": "草稿",
                "pending": True,
                "abnormal": risk_entry.get("严重程度") == "高风险",
                "_risk_id": risk_entry.get("id"),
                "_linked_risk": risk_entry.get("登记编号", ""),
                # 建议与风险共用同一份确认单，采纳时按同一资格判断独立校验。
                "_confirmation_id": confirmation_id,
                "_confirmation_code": confirmation_code,
                "_credential_state": risk_entry.get("_credential_state", "formal"),
                "_trial_only": False,
            }
            repl_rows.append(repl_record)
