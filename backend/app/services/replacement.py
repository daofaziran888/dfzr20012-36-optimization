"""修正建议领域服务：采纳前独立校验风险来源确认单的正式送审凭据。

即使关联草案被标成可用或事后启用，只要建议绑定的是「仅旧试算确认」的确认单，
采纳就必须被拒绝；只有与风险登记共用同一份正式确认单的建议才能采纳并生成审批节点。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ReplacementService(BaseModuleService):
    MODULE = "replacement"
    ENTITY = "建议条目"
    OPERATION_TERM = "采纳建议"
    LIST_FIELDS = ["原文摘录", "风险说明", "修正方案", "增补条款", "登记编号", "负责人", "生效版本", "来源确认单", "备注说明"]
    REQUIRED_FIELDS = ["原文摘录", "风险说明", "修正方案"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"采纳建议": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """采纳建议前独立核验正式凭据，通过后自动创建审批节点。"""
        context = context or {}
        from app.services.confirmation import RiskSourceConfirmationService

        confirmation_svc = RiskSourceConfirmationService()

        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

            if action == "采纳建议":
                # 独立校验：不看草案「试用可用」标记，只看建议自身绑定的确认单
                # 是否仍是可送审的正式凭据，并重新核对来源当前生效状态。
                eligibility = confirmation_svc.adoption_eligibility(entry)
                if not eligibility["eligible"]:
                    return None, eligibility["message"]
                entry["_adoption_verified"] = True
                entry["_adoption_credential_code"] = eligibility["verdict"].get("sheet_code", "")
                operator = context.get("operator") or context.get("actor")
                if operator:
                    entry["负责人"] = str(operator)

            entry, msg = super()._run_action(entry_id, action)

        # 在 edit 上下文外创建跨模块记录
        if entry and action == "采纳建议":
            self._create_approval_node(entry, context)
        return entry, msg

    def adoption_eligibility(self, entry_id: int) -> dict[str, Any]:
        """供建议页「校验送审资格」按钮与路由调用的只读核验。"""
        from app.services.confirmation import RiskSourceConfirmationService

        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return {"ok": False, "eligible": False, "message": f"建议条目 {entry_id} 不存在"}
        return RiskSourceConfirmationService().adoption_eligibility(entry)

    def _create_approval_node(
        self,
        replacement: dict[str, Any],
        context: dict[str, Any] | None = None,
    ) -> None:
        """为采纳的修正建议创建审批节点到审批流程模块。"""
        context = context or {}
        adopter = context.get("operator") or context.get("actor") or replacement.get("负责人", "")
        with store.edit("approval"):
            approval_rows = store.rows("approval")
            max_id = max((int(row.get("id", 0)) for row in approval_rows), default=0) + 1

            approval_record = {
                "id": max_id,
                "审批人": adopter,
                "审批意见": "",
                "审批时间": "",
                "流转状态": "待审批",
                "登记编号": f"APPR-{max_id:04d}",
                "负责人": adopter,
                "生效版本": replacement.get("生效版本", ""),
                "备注说明": f"修正建议「{replacement.get('登记编号', '')}」已采纳，待审批\n"
                           f"修正方案：{replacement.get('修正方案', '')}\n"
                           f"送审凭据：{replacement.get('_adoption_credential_code') or replacement.get('来源确认单', '')}",
                "status": "草稿",
                "pending": True,
                "abnormal": False,
                "_replacement_id": replacement.get("id"),
                "_replacement_code": replacement.get("登记编号", ""),
                "_confirmation_id": replacement.get("_confirmation_id"),
                "_credential_state": "formal",
            }
            approval_rows.append(approval_record)

    def get_suggestions_for_contract(self, contract_name: str) -> list[dict[str, Any]]:
        """获取指定合同的所有修正建议。"""
        rows = store.rows(self.MODULE)
        return [
            row for row in rows
            if contract_name in str(row.get("原文摘录", ""))
        ]
