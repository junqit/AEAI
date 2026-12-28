"""AETargetCapability - 根因生成目标能力 mixin。

根据 born_action 的决策原因，请求 LLM 生成单一明确目标；回包按调用方传入的 AEFunction 路由到调用方自己的接收方法，
由调用方经 apply_target_from_data 写入 input.goal 后 continuation。
"""
from common.AELLMEnums import AELLMDataType
import logging

from WorkFlows.FlowWork.AEFlowKeys import AE_TARGET

from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from WorkFlows.FlowWork.AEFlowOutput import AEFlowCompleteResult
from Roles.RoleBase.AEAction.AEActionType import AEAction
from Context.Context.AELLMPayload import AELLMPayload, llm_placeholder
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class AETargetCapability(AEFlowInfo):
    """根因生成目标能力 mixin：根据决策原因请求生成目标，回包路由到调用方自己的接收方法。"""

    # 请求 LLM 根据决策原因生成目标；回包按 ae_function 路由到调用方自己的接收方法。
    def requestTargetFromReason(self, ae_function: AEFunctional) -> None:
        born_action = self.get_born_action()
        reason = born_action.reason if born_action is not None else ""
        out_schema = self.generateFlowOutput(ae_function, {
            AE_TARGET: llm_placeholder(AELLMDataType.string),
            # AE_CONSTRAINT: llm_placeholder(AELLMDataType.string),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "根据决策原因生成一个目标。\n"
            "填写以下字段：\n"
            "- target：单一的整体目标，概括决策原因要解决的问题，不拆解为多个目标\n"
            # "- constraint：该目标的约束，只写与决策原因直接相关的任务内容，不写输出格式方面的要求\n"
            f"决策原因：{reason}"
        )
        self.flow_send_request(payload)

    # 从 LLM 回包提取目标写入 input.goal，返回是否成功
    def apply_target_from_data(self, data) -> bool:
        goal = data.get(AE_TARGET) if isinstance(data, dict) else None
        if goal is None and isinstance(data, str):
            goal = data
        goal = str(goal or "").strip()
        # constraint = ""
        # if isinstance(data, dict):
        #     constraint = str(data.get(AE_CONSTRAINT, "") or "").strip()
        if not goal:
            self.flow_complete("生成 '子任务目标'，llm 未返回", AEFlowCompleteResult.error)
            return False
        # if not constraint:
        #     self.flow_complete("生成 '约束条件'，llm 未返回", AEFlowCompleteResult.error)
        #     return False
        if self.input is not None:
            self.input.set_goal(goal)
            # self.input.set_constraint(constraint)
        self.mark_action_used(AEAction.optimize_goal)
        logger.info("[%s][d=%s] 根因生成目标: goal=%s", self.ident[:8], self.deepth, goal[:80])
        return True
