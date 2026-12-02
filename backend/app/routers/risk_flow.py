"""风险来源确认单与规则试算的专用接口。

通用资源路由负责模块列表/详情和标准动作；本路由承载跨模块的资格流程：
规则来源核对、内审复核、旧试算按正式来源重新核验、凭正式确认单继续登记、
生成仅试算修订、建议采纳前的独立送审资格校验、草案试用可用标记。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services.confirmation import RiskSourceConfirmationService
from app.services.replacement import ReplacementService
from app.services.rule_set import RuleSetService

router = APIRouter(prefix="/api", tags=["风险来源确认"])


class AuditReviewPayload(BaseModel):
    reviewer: str = ""
    role: str = ""
    opinion: str | None = None
    decision: str = "复核通过"


class OperatorPayload(BaseModel):
    operator: str = ""
    actor: str | None = None
    source_ref: str | None = None


class RegisterRiskPayload(BaseModel):
    operator: str = ""
    contract_name: str | None = None


class MarkUsablePayload(BaseModel):
    operator: str = ""
    usable: bool = True


def _operator(payload: BaseModel) -> str:
    return str(getattr(payload, "operator", "") or getattr(payload, "actor", "") or "法务")


@router.get("/rule-sources")
def rule_sources() -> dict[str, Any]:
    """同一业务编号下内置来源与法务来源的注册表及两处状态一致性核对。"""
    return RiskSourceConfirmationService().source_registry()


@router.post("/risk_confirmation/{sheet_id}/audit-review", response_model=ActionResult)
def audit_review(sheet_id: int, payload: AuditReviewPayload) -> ActionResult:
    sheet, message = RiskSourceConfirmationService().audit_review(
        sheet_id,
        reviewer=payload.reviewer,
        role=payload.role,
        opinion=payload.opinion or "",
        decision=payload.decision,
    )
    return ActionResult(ok=sheet is not None, message=message, entry=sheet)


@router.post("/risk_confirmation/{sheet_id}/reverify", response_model=ActionResult)
def reverify(sheet_id: int, payload: OperatorPayload) -> ActionResult:
    sheet, message = RiskSourceConfirmationService().reverify(
        sheet_id,
        operator=_operator(payload),
        source_ref=payload.source_ref,
    )
    return ActionResult(ok=sheet is not None, message=message, entry=sheet)


@router.post("/risk_confirmation/{sheet_id}/register", response_model=ActionResult)
def register_risk(sheet_id: int, payload: RegisterRiskPayload) -> ActionResult:
    risk, message = RiskSourceConfirmationService().register_risk_from_sheet(
        sheet_id,
        operator=payload.operator or "法务",
        contract_name=payload.contract_name,
    )
    return ActionResult(ok=risk is not None, message=message, entry=risk)


@router.post("/risk_confirmation/{sheet_id}/trial-revision", response_model=ActionResult)
def create_trial_revision(sheet_id: int, payload: OperatorPayload) -> ActionResult:
    replacement, message = RiskSourceConfirmationService().create_trial_revision(
        sheet_id, operator=_operator(payload)
    )
    return ActionResult(ok=replacement is not None, message=message, entry=replacement)


@router.get("/replacement/{entry_id}/adoption-eligibility")
def adoption_eligibility(entry_id: int) -> dict[str, Any]:
    """建议页在点「采纳建议」前的独立送审资格校验（只读）。"""
    return ReplacementService().adoption_eligibility(entry_id)


@router.post("/rule_set/{rule_id}/mark-usable", response_model=ActionResult)
def mark_rule_usable(rule_id: int, payload: MarkUsablePayload) -> ActionResult:
    entry = RuleSetService().mark_usable(
        rule_id, usable=payload.usable, operator=payload.operator
    )
    if entry is None:
        return ActionResult(ok=False, message=f"规则 {rule_id} 不存在")
    return ActionResult(
        ok=True,
        message=(
            f"规则 {entry.get('登记编号')} 已标记为试算可用；该标记不代表正式启用，"
            "正式登记与采纳仍以风险来源确认单的正式凭据为准"
            if payload.usable
            else f"规则 {entry.get('登记编号')} 已取消试算可用标记"
        ),
        entry=entry,
    )
