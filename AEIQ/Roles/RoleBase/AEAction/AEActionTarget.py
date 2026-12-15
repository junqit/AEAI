"""AEActionTarget - 根因生成目标能力 mixin。

根据 born_action 的决策原因，请求 LLM 生成单一明确目标；回包按调用方传入的 AEFunction 路由到调用方自己的接收方法，
由调用方经 apply_target_from_data 写入 input.goal 后 continuation。
"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT, AEFlowInfo
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class AEActionTarget(AEFlowInfo):
    """根因生成目标能力 mixin：根据决策原因请求生成目标，回包路由到调用方自己的接收方法。"""

    # 请求 LLM 根据决策原因生成目标；回包按 ae_function 路由到调用方自己的接收方法。
    def requestTargetFromReason(self, ae_function: AEFunctional) -> None:
        reason = self.born_action.reason if self.born_action is not None else ""
        out_schema = self.generateFlowOutput(ae_function, {AE_CONTENT: llm_generate("根据决策原因生成的单一明确可执行目标")})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            f"根据【决策原因】，生成当前目标的一个子目标。子目标为单一、明确的单体任务，由系统独立完成、无需用户参与。仅输出目标本身。\n"
            "\n"
            f"【决策原因】\n{reason}"
        )
        self.flow_send_request(payload)

    # goal 取 born_action.reason（决策原因本身），不取 LLM 生成的子目标——避免逐层窄化导致深度递归
    # data 作为回包仍传入，reason 缺失时回退到 data 内容
    def apply_target_from_data(self, data) -> bool:
        goal = self.born_action.reason if self.born_action is not None else ""
        if not goal:
            goal = data.get(AE_CONTENT) if isinstance(data, dict) else (data if isinstance(data, str) else "")
        goal = str(goal or "").strip()
        if self.input is not None:
            self.input.set_goal(goal)
        logger.info("[%s][d=%s] 决策目标: goal=%s", self.title, self.deepth, goal[:80])
        return bool(goal)
