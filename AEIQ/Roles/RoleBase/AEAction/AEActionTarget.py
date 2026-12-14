"""AEActionTarget - 根因生成目标能力 mixin。

根据 born_action 的决策原因，请求 LLM 生成单一明确子目标；目标就绪后以 bool(goal)
驱动 callback 完成 continuation（completion / born_action 子 flow 用）。
"""
import logging
from typing import Optional, Callable

from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class AEActionTargetFunction(AEFunctional):
    """根因生成目标回包功能性方法名。"""
    receiveTargetFromReason = "receiveTargetFromReason"


class AEActionTarget(AEFlowInfo):
    """根因生成目标能力 mixin：根据决策原因生成子目标，目标就绪后驱动 callback。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # target 生成完成后的回调
        self._target_callback: Optional[Callable[[bool], None]] = None

    # 根据决策原因请求生成目标；completion（born_action）由 callback 驱动
    def requestTargetFromReason(self, callback: Optional[Callable[[bool], None]] = None) -> None:
        self._target_callback = callback
        reason = self.born_action.reason if self.born_action is not None else ""
        out_schema = self.generateFlowOutput(AEActionTargetFunction.receiveTargetFromReason, {AE_CONTENT: llm_generate("根据决策原因生成的单一明确可执行目标")})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            f"根据【决策原因】，生成当前目标的一个子目标——必须是子目标，且是一个明确的单体任务。目标任务由当前系统完成，不要询问用户。仅输出目标本身。\n"
            "\n"
            f"【决策原因】\n{reason}"
        )
        self.flow_send_request(payload)

    # 接收生成的目标，存入 input.goal；以 bool(goal) 调 callback 驱动 continuation
    def receiveTargetFromReason(self, data: dict) -> bool:
        goal = data.get(AE_CONTENT) if isinstance(data, dict) else None
        if goal is None and isinstance(data, str):
            goal = data
        if self.input is not None:
            self.input.set_goal(goal or "")
        logger.info("[%s][d=%s] 根因生成目标: goal=%s", self.title, self.deepth, self.input.get_goal() if self.input else "")
        success = bool(self.input.get_goal() if self.input else goal)
        if self._target_callback is not None:
            self._target_callback(success)
        return True
