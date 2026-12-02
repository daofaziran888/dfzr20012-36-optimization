"""审查规则领域服务：管理审查规则配置，提供规则导入导出、启用禁用和扫描联动。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.rule_engine import RULES, get_enabled_rules
from app.store import store


class RuleSetService(BaseModuleService):
    MODULE = "rule_set"
    ENTITY = "规则"
    OPERATION_TERM = "启用规则"
    LIST_FIELDS = ["规则名称", "适用情形", "触发条件", "建议方案", "登记编号", "规则来源", "同源编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["规则名称", "适用情形", "触发条件"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"启用规则": "已确认", "确认启用": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """启用法务草案时登记来源生效事件；内置来源保持独立有效，不被联动改写。"""
        context = context or {}
        with store.edit(self.MODULE):
            entry, msg = super()._run_action(entry_id, action)
            if entry is not None and action in ("启用规则", "确认启用"):
                from app.services.confirmation import now_text

                operator = context.get("operator") or context.get("actor") or entry.get("负责人", "法务")
                entry["规则来源"] = entry.get("规则来源") or "法务录入规则"
                entry["来源状态"] = "正式生效"
                entry["启用时间"] = now_text()
                entry["启用操作人"] = str(operator)
        if entry is not None and action in ("启用规则", "确认启用"):
            # 给引用该来源的历史确认单留痕；旧试算单的冻结资格不因此升级。
            from app.services.confirmation import RiskSourceConfirmationService
            RiskSourceConfirmationService().record_source_enabled(entry, str(context.get("operator") or entry.get("启用操作人") or "法务"))
        return entry, msg

    def mark_usable(self, rule_id: int, usable: bool = True, operator: str = "") -> dict[str, Any] | None:
        """把草稿标记为「试算可用」。

        该标记只表示允许在试算台预览依据，绝不等于正式启用，
        采纳/登记的正式凭据校验不会承认它。
        """
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, rule_id)
            if entry is None:
                return None
            entry["试用可用"] = bool(usable)
            entry["可用标记"] = "试算可用" if usable and entry.get("status") != "已确认" else ""
            entry["可用标记操作人"] = operator or entry.get("负责人", "法务")
            return entry

    def import_builtin_rules(self) -> dict[str, Any]:
        """将内置规则引擎中的规则导入到审查规则模块。"""
        with store.edit(self.MODULE):
            existing = store.rows(self.MODULE)
            max_id = max((int(row.get("id", 0)) for row in existing), default=0)
            imported_count = 0

            for rule in RULES:
                max_id += 1
                existing.append({
                    "id": max_id,
                    "规则名称": rule["name"],
                    "适用情形": rule["category"],
                    "触发条件": "、".join(rule["keywords"]),
                    "建议方案": rule["suggestion"],
                    "登记编号": f"RULE-{max_id:04d}",
                    "负责人": "系统导入",
                    "生效版本": f"v{rule['id']}",
                    "备注说明": f"风险等级：{rule['risk_level']}，引擎规则ID：{rule['id']}",
                    "status": "已确认" if rule["enabled"] else "草稿",
                    "pending": not rule["enabled"],
                    "abnormal": False,
                })
                imported_count += 1

        return {"imported": imported_count, "total_rules": len(RULES)}

    def get_enabled_rule_names(self) -> list[str]:
        """获取所有已启用规则的名称列表，供扫描引擎参考。"""
        rows = store.rows(self.MODULE)
        return [
            row.get("规则名称", "")
            for row in rows
            if row.get("status") == "已确认" and not row.get("abnormal")
        ]

    def toggle_rule(self, rule_id: int, enabled: bool) -> dict[str, Any] | None:
        """启用或禁用规则。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, rule_id)
            if entry is None:
                return None
            entry["status"] = "已确认" if enabled else "草稿"
            entry["pending"] = not enabled
            # 同步更新引擎中的规则状态
            rule_name = entry.get("规则名称", "")
            for engine_rule in RULES:
                if engine_rule["name"] == rule_name:
                    engine_rule["enabled"] = enabled
                    break
            return entry
