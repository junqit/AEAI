"""AEFlowContext - 步骤结论上下文。

记录两部分：
1. action_results：当前 flow 各 action 的结论（clarify/optimize/gather/verify/execute）。
2. subflow_results：子 flow 的目标与结果（子 flow 完成时记录）。

请求 LLM 时（flow_send_llm_request）添加的是 subflow_results（子 flow 目标与结果）作为背景。
"""
import time
from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class AEStepResult:
    """单步结果：action + target + result。

    action 非空时为 action 结论；action 空时为 subflow 结果（只有 target + result）。
    """
    action: str = ""
    target: str = ""
    result: str = ""

    # 合并 action + target + result 返回（action 空则跳过）
    def to_prompt(self) -> str:
        parts = []
        if self.action:
            parts.append(f"[{self.action}]")
        if self.target:
            parts.append(f"目标：{self.target}")
        if self.result:
            parts.append(f"结果：{self.result}")
        return "\n".join(parts)


@dataclass(frozen=True)
class ActionResult:
    """LLM 决策回包结论：action + reason（整体解析自决策回包 data，只读）。"""
    action: str = ""
    reason: str = ""

    @classmethod
    def from_data(cls, data) -> "ActionResult":
        """从决策回包 data 整体解析 action/reason。"""
        if not isinstance(data, dict):
            data = {}
        return cls(
            action=str(data.get("action", "") or "").strip(),
            reason=str(data.get("reason", "") or "").strip(),
        )


@dataclass
class AELLMExchange:
    """单次 LLM 交互：USER 问题 + LLM 回复 + 时间戳。"""
    user: str = ""
    response: str = ""
    timestamp: float = field(default_factory=time.time)


@dataclass
class AEFlowContext:
    """步骤结论上下文：记录 action 决策结论与 subflow 目标/结果（私有字段，经方法访问）。"""

    _subflow_results: List[AEStepResult] = field(default_factory=list)
    _action_catalog: Dict[str, str] = field(default_factory=dict)
    _llm_history: List[AELLMExchange] = field(default_factory=list)

    # ==================== 状态查询 ====================

    def has_subflow_results(self) -> bool:
        """是否已有子 flow 结果。"""
        return bool(self._subflow_results)

    def get_subflow_results(self) -> list:
        """返回子 flow 的结果列表（仅 result，不含目标）。"""
        return [s.result for s in self._subflow_results if s.result]

    def get_action_description(self, action: str) -> str:
        """获取单个 action 的规则与范围描述。"""
        return self._action_catalog.get(action, "")

    def get_action_count(self) -> int:
        """获取已收到的 action 个数。"""
        return len(self._action_catalog)

    # ==================== 写入方法 ====================

    def set_action(self, action: str, description: str) -> None:
        """添加/更新单个 action 的规则与范围描述。"""
        self._action_catalog[action] = description

    def record_subflow_result(self, flow) -> None:
        """记录一个子 flow 的目标与结果（接收 flow，按 target 去重）。"""
        target = flow.input.get_target() if flow.input else ""
        result = flow.output.outResult or "" if flow.output else ""
        for s in self._subflow_results:
            if s.target == target:
                s.result = result
                return
        self._subflow_results.append(AEStepResult(action="", target=target, result=result))

    # ==================== 序列化（请求 LLM 时添加 subflow 目标与结果） ====================

    def get_subflow_context(self) -> str:
        """返回子 flow 目标与结果文本（请求 LLM 时作为背景添加）。"""
        if not self._subflow_results:
            return ""
        return "\n\n".join(s.to_prompt() for s in self._subflow_results)

    def record_llm_request(self, user_content: str) -> None:
        """记录 USER 问题（待补 response）。"""
        self._llm_history.append(AELLMExchange(user=user_content))

    def record_llm_response(self, response: str) -> None:
        """记录 LLM 回复（补到最近请求）。"""
        if self._llm_history:
            self._llm_history[-1].response = response

    def get_llm_history(self) -> str:
        """返回历次 LLM 交互文本（USER 问题 + LLM 回复）。"""
        if not self._llm_history:
            return ""
        lines = []
        for i, h in enumerate(self._llm_history):
            lines.append(f"—— 第 {i + 1} 次 ——")
            lines.append(f"问题: {h.user}")
            if h.response:
                lines.append(f"回复: {h.response}")
        return "\n".join(lines)
