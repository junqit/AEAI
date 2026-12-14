"""AEActionTarget - 根因生成目标能力 mixin。

根据 born_action 的决策原因，请求 LLM 生成单一明确子目标；回包按调用方传入的 AEFunction 路由到调用方自己的接收方法，
由调用方经 _apply_target_from_data 写入 input.goal 后 continuation。
"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT, AEFlowInfo
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class AEActionTarget(AEFlowInfo):
    """根因生成目标能力 mixin：根据决策原因请求生成子目标，回包路由到调用方自己的接收方法。"""

    # 请求 LLM 根据决策原因生成子目标；回包按 ae_function 路由到调用方自己的接收方法。
    def requestTargetFromReason(self, ae_function: AEFunctional) -> None:
        reason = self.born_action.reason if self.born_action is not None else ""
        out_schema = self.generateFlowOutput(ae_function, {AE_CONTENT: llm_generate("根据决策原因生成的单一明确可执行目标")})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            f"根据【决策原因】，生成当前目标的一个子目标——必须是子目标，且是一个明确的单体任务。目标任务由当前系统完成，不要询问用户。仅输出目标本身。\n"
            "\n"
            f"【决策原因】\n{reason}"
        )
        self.flow_send_request(payload)

    # 从回包提取 goal 写入 input.goal，返回是否成功（供调用方接收方法复用）
    def _apply_target_from_data(self, data) -> bool:
        goal = data.get(AE_CONTENT) if isinstance(data, dict) else None
        if goal is None and isinstance(data, str):
            goal = data
        if self.input is not None:
            self.input.set_goal(goal or "")
        logger.info("[%s][d=%s] 根因生成目标: goal=%s", self.title, self.deepth, self.input.get_goal() if self.input else "")
        return bool(self.input.get_goal() if self.input else goal)
