"""Carry quantitative rejection through report and API boundaries."""
QUANTITATIVE_BLOCK_MESSAGE = (
    "量化分析未完成：关键输入或可用候选未满足要求。"
    "研究资料仅供核验，不能替代录取概率或可执行志愿方案。"
)


def quantitative_rejection_update(blocker: dict, *, current_agent: str) -> dict:
    """Invalidate previous artifacts without discarding source-research material."""
    from langchain_core.messages import AIMessage
    from models.audit_result import AuditResult, AuditStatus

    return {
        "quantitative_blocker": blocker,
        "game_matrix": None,
        "report_draft": None,
        "audit_result": AuditResult(
            status=AuditStatus.REJECT_LOGIC,
            issues=[QUANTITATIVE_BLOCK_MESSAGE],
            fix_suggestions=["根据拒绝原因补齐考生输入或官方专业组历史与来源，修复后重新计算。"],
        ),
        "human_approved": False,
        "current_agent": current_agent,
        "debug_logs": [f"[QUANTITATIVE_BLOCKED] {blocker.get('code', 'unknown')}"],
        "messages": [AIMessage(content=QUANTITATIVE_BLOCK_MESSAGE)],
    }
