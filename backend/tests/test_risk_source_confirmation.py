"""风险来源确认单资格核验验收测试。

完整复刻任务场景：同一业务编号 vR014 / 引擎 R014 存在两个来源——
内置规则 R014 始终正式有效，法务把新规则录成草案 RULE-0006 并试算，
产生只有旧试算确认的预测单与试算修订。切换生效（启用草案）后：

1. 从旧试算页面明确申请按正式来源重新核验 → 出具新的正式确认单，
   凭它本次可以继续登记风险并生成正式修正建议，整条采纳→审批→签章链路畅通；
2. 另一位法务从建议页尝试采纳「只有旧试算确认」的修订 → 独立资格校验拒绝，
   不生成审批节点；即使草案已启用或被标成试用可用，旧试算单也不被追认；
3. 只有具备内审角色的复核人能复核试算与正式两类结果。
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.usefixtures("clean_db")

CLAUSE_COMPENSATION = (
    "第8条 赔偿范围：因乙方违约导致甲方损失的赔偿范围在本合同中未作明确规定，"
    "双方同意按实际发生的损失计算。"
)


def _fresh_services():
    from app.services.confirmation import RiskSourceConfirmationService
    from app.services.rule_trial import RuleTrialService
    from app.services.rule_set import RuleSetService
    from app.services.risk_entry import RiskEntryService
    from app.services.replacement import ReplacementService
    from app.services.approval import ApprovalService
    from app.store import store
    return (
        RiskSourceConfirmationService(),
        RuleTrialService(),
        RuleSetService(),
        RiskEntryService(),
        ReplacementService(),
        ApprovalService(),
        store,
    )


def test_dual_source_registry_shows_same_number_two_sources():
    conf, _, _, _, _, _, _ = _fresh_services()
    registry = conf.source_registry()
    group = next(g for g in registry["groups"] if g["shared_number"] == "R014")
    refs = {s["ref"] for s in group["sources"]}
    assert "builtin:R014" in refs and "rule_set:6" in refs
    builtin = conf.resolve_source("builtin:R014")
    draft = conf.resolve_source("rule_set:6")
    assert builtin["formally_effective"] is True
    assert draft["status"] == "草稿" and draft["formally_effective"] is False
    assert "草案待启用" in group["consistency"]


def test_trial_only_previews_basis_and_creates_no_formal_records():
    conf, trial_svc, _, _, _, _, store = _fresh_services()
    risk_before = len(store.rows("risk_entry"))
    repl_before = len(store.rows("replacement"))

    trial, missing = trial_svc.run_trial({
        "规则来源": "rule_set:6",
        "试算文本": CLAUSE_COMPENSATION,
        "合同名称": "验收试算合同",
        "试算人": "张法务",
    })
    assert missing == [] and trial is not None
    assert trial["命中数量"] == 1
    finding = trial["_findings"][0]
    assert finding["rule_id"] == "R014"
    assert finding["matched_excerpts"]
    assert finding["basis_text"]

    sheet = conf.get_sheet(trial["_confirmation_ids"][0])
    assert sheet["_kind"] == "trial"
    assert sheet["资格判定"] == "仅试算预测"
    assert sheet["确认状态"] == "试算确认"
    # 试算不得写入正式风险记录或正式修正建议
    assert len(store.rows("risk_entry")) == risk_before
    assert len(store.rows("replacement")) == repl_before


def test_reverify_before_enable_is_rejected():
    conf, _, rule_svc, _, _, _, _ = _fresh_services()
    # 种子 RSC-0001 是旧试算单，引用仍为草稿的 RULE-0006
    sheet = conf.get_sheet(1)
    assert sheet["_kind"] == "trial"
    new_sheet, message = conf.reverify(1, operator="张法务")
    assert new_sheet is None
    assert "尚未正式启用" in message or "草稿" in message


def test_another_legal_cannot_adopt_old_trial_only_revision():
    conf, _, rule_svc, _, repl_svc, _, store = _fresh_services()
    old_repl = store.find("replacement", 4)
    assert old_repl["_confirmation_id"] == 1 and old_repl["_trial_only"] is True

    # 草稿标成「试用可用」但未启用：采纳仍必须被拦截
    rule_svc.mark_usable(6, True, operator="张法务")
    eligibility = repl_svc.adoption_eligibility(4)
    assert eligibility["eligible"] is False
    assert "正式凭据" in eligibility["message"] or "送审" in eligibility["message"]

    adopted, message = repl_svc.run_action(4, "采纳建议", context={"operator": "周法务"})
    assert adopted is None
    assert "试算" in message and ("正式凭据" in message or "送审" in message)
    assert not [a for a in store.rows("approval") if a.get("_replacement_id") == 4]

    # 法务随后启用草案：旧试算单的冻结判定仍不得被追认
    rule, msg = rule_svc.run_action(6, "启用规则", context={"operator": "张法务"})
    assert rule is not None and rule["status"] == "已确认"
    old_sheet = conf.get_sheet(1)
    assert old_sheet["资格判定"] == "仅试算预测"
    assert old_sheet["确认状态"] == "试算确认"

    adopted, message = repl_svc.run_action(4, "采纳建议", context={"operator": "周法务"})
    assert adopted is None, "只有旧试算确认的修订在草案启用后仍不得采纳"
    assert not [a for a in store.rows("approval") if a.get("_replacement_id") == 4]


def test_full_switch_scenario_reverify_register_adopt_chain():
    conf, _, rule_svc, risk_svc, repl_svc, approval_svc, store = _fresh_services()

    # 切换生效：法务启用草案；同一编号的内置规则仍有效
    rule, _ = rule_svc.run_action(6, "启用规则", context={"operator": "张法务"})
    assert rule["status"] == "已确认"
    assert conf.resolve_source("builtin:R014")["formally_effective"] is True
    assert conf.resolve_source("rule_set:6")["formally_effective"] is True

    # 从旧试算页面明确申请按正式来源重新核验
    formal_sheet, message = conf.reverify(1, operator="张法务")
    assert formal_sheet is not None, message
    assert formal_sheet["_kind"] == "reverify"
    assert formal_sheet["资格判定"] == "可正式登记"
    assert formal_sheet["确认状态"] == "重新核验正式"
    assert formal_sheet["_reverify_of"] == 1
    assert formal_sheet["_source_ref"] == "rule_set:6"

    # 本次仍想继续登记：凭新正式单创建风险并执行登记风险
    risk, message = conf.register_risk_from_sheet(formal_sheet["id"], operator="张法务")
    assert risk is not None, message
    confirmed, msg = risk_svc.run_action(risk["id"], "登记风险", context={"operator": "张法务"})
    assert confirmed is not None, msg
    assert confirmed["status"] == "已确认"

    linked_repls = [r for r in store.rows("replacement") if r.get("_risk_id") == risk["id"]]
    assert len(linked_repls) == 1
    formal_repl = linked_repls[0]
    assert formal_repl["_confirmation_id"] == formal_sheet["id"]
    assert formal_repl["_credential_state"] == "formal"

    # 另一位法务从建议页采纳这份有正式凭据的修订：成功并生成审批节点
    adopted, msg = repl_svc.run_action(formal_repl["id"], "采纳建议", context={"operator": "周法务"})
    assert adopted is not None, msg
    approvals = [a for a in store.rows("approval") if a.get("_replacement_id") == formal_repl["id"]]
    assert len(approvals) == 1
    assert approvals[0]["审批人"] == "周法务"
    assert approvals[0]["_confirmation_id"] == formal_sheet["id"]

    # 审批通过 → 签章链路继续
    approved, msg = approval_svc.run_action(approvals[0]["id"], "审批通过", context={"operator": "陈审批"})
    assert approved is not None, msg
    stamps = [s for s in store.rows("stamp") if s.get("_approval_id") == approvals[0]["id"]]
    assert len(stamps) == 1 and stamps[0]["签章类型"] == "合同专用章"

    # 同一时刻，只有旧试算确认的 REPL-0004 仍被另一位法务尝试采纳并被拒绝
    denied, deny_msg = repl_svc.run_action(4, "采纳建议", context={"operator": "周法务"})
    assert denied is None
    assert "RSC-0001" in deny_msg


def test_internal_audit_role_can_review_both_trial_and_formal_sheets():
    conf, trial_svc, _, _, _, _, _ = _fresh_services()

    # 无内审资格的角色不得复核
    sheet, message = conf.audit_review(1, reviewer="周法务", role="业务人员", opinion="随便看看")
    assert sheet is None and "内审" in message

    # 有资格的内审复核旧试算结果
    sheet, message = conf.audit_review(
        1, reviewer="陈内审", role="内部审计", opinion="依据与草案触发条件一致"
    )
    assert sheet is not None and sheet["复核结论"] == "复核通过"
    assert sheet["复核人"] == "陈内审"

    # 发起一次新试算并复核其预测单，验证内审可复核各自结果
    trial, _ = trial_svc.run_trial({"规则来源": "builtin:R014", "试算文本": CLAUSE_COMPENSATION})
    trial_sheet_id = trial["_confirmation_ids"][0]
    sheet2, message = conf.audit_review(
        trial_sheet_id, reviewer="陈审计", role="内审", opinion="内置来源依据充分"
    )
    assert sheet2 is not None and sheet2["复核结论"] == "复核通过"


def test_scan_pipeline_issues_shared_formal_confirmation():
    from app.services.clause_scanner import ClauseScannerService
    from app.services.rule_set import RuleSetService

    conf, _, _, risk_svc, repl_svc, _, store = _fresh_services()
    RuleSetService().import_builtin_rules()
    scanner = ClauseScannerService()
    result = scanner.scan_contract(
        "资格核验扫描合同",
        "违约金超过总额百分之五十.赔偿范围未作明确规定.甲方可随时单方解除合同.",
    )
    assert result["findings_count"] >= 2
    risks = risk_svc.query_by_contract("资格核验扫描合同")
    assert len(risks) >= 1
    risk = risks[0]
    sheet = conf.sheet_for_risk(risk)
    assert sheet is not None and sheet["资格判定"] == "可正式登记"

    updated, msg = risk_svc.run_action(risk["id"], "登记风险")
    assert updated is not None, msg
    linked = [r for r in store.rows("replacement") if r.get("_risk_id") == risk["id"]]
    assert len(linked) >= 1
    adopted, adopt_msg = repl_svc.run_action(linked[0]["id"], "采纳建议")
    assert adopted is not None, adopt_msg
