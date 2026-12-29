"""AEActionType - LLM 可自主选择的行动枚举。"""
from enum import Enum


class AEAction(str, Enum):
    """LLM 可自主选择的行动。"""
    clarify_role = "clarify_role"       # 明确角色身份与能力范围
    optimize_goal = "optimize_goal"     # 优化目标，使其更准确、明确、可执行
    gather_context = "gather_context"   # 获取背景信息
    parallel_decompose = "parallel_decompose"             # 拆解为并行子任务
    serial_decompose = "serial_decompose"                   # 拆解为串行子任务
    execute_task = "execute_task"       # 执行无法再拆解的任务
    program_task = "program_task"       # 任务程序化（默认不开放，按需启用）
    complete = "complete"               # 汇总子结果并输出最终结论
