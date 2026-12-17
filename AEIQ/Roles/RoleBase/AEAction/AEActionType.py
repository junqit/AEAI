"""AEActionType - LLM 可自主选择的行动枚举。"""
from enum import Enum


class AEAction(str, Enum):
    """LLM 可自主选择的行动。"""
    clarify_role = "clarify_role"       # 明确角色身份与能力范围
    optimize_goal = "optimize_goal"     # 优化目标（含成功标准/约束）
    gather_context = "gather_context"   # 获取背景信息
    execute_script = "execute_script"   # 程序化获取/处理
    decompose = "decompose"             # 拆解为子任务
    # verify = "verify"                   # 任务完成验证（暂禁用）
    complete = "complete"               # 汇总子结果并输出最终结论
    answer = "answer"                   # LLM 直接作答（简单问题旁路终态）
