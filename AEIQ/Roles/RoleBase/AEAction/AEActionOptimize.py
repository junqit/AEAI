"""AEActionOptimize - 目标优化能力 mixin。

根据当前角色身份与能力范围，把原始目标补充完整，使其更准确、明确、可执行，方便 LLM 理解与执行。
角色身份与能力范围经 role_brief 作为 system 消息传入，不需要单独生成 prompt 模板。
"""
from common.AELLMEnums import AELLMDataType
import logging

from WorkFlows.FlowWork.AEFlowKeys import AE_TARGET, AE_CONSTRAINT
from Context.Context.AELLMPayload import AELLMPayload, llm_placeholder
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from WorkFlows.FlowWork.AEFlowOutput import AEFlowCompleteResult
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AEActionOptimizeFunction(AEFunctional):
    """目标优化回包功能性方法名。"""
    receiveOptimizeInput = "receiveOptimizeInput"      # 接收优化后的目标，存入 input.goal


class AEActionOptimize(AEFlowInfo):
    """目标优化能力 mixin：根据角色身份与能力范围，把【当前任务】优化为更准确、明确、可执行的目标。"""

    # 根据当前角色身份与能力范围，把【当前任务】补充完整（role_brief 已在 system 消息中）
    def do_optimize(self, action_result: AEActionInfo) -> None:
        current_goal = self.input.get_target() if self.input is not None else ""
        if not current_goal:
            logger.warning("[%s][d=%s] 无【当前任务】，跳过目标优化", self.title, self.deepth)
            if self.input is not None:
                self.input.set_goal("")
            return
        out_schema = self.generateFlowOutput(AEActionOptimizeFunction.receiveOptimizeInput, {
            AE_TARGET: llm_placeholder(AELLMDataType.string),
            AE_CONSTRAINT: llm_placeholder(AELLMDataType.string),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "根据当前角色身份与能力范围，把【当前任务】补充完整，使其更准确、明确、可执行，并生成子任务约束。\n"
            "必须填写以下两个字段，缺一不可：\n"
            "- target：优化后的目标，只写目标\n"
            "- constraint：该目标的约束，即子任务遵守的限制，只写约束；与【当前任务】直接相关，客观陈述，不写输出格式方面的要求\n"
            "要求：\n"
            "- 不偏离原始目标的原意\n"
            "- 目标须可由系统独立完成\n"
            "- 不回答问题、不解释"
        )
        self.flow_send_request(payload)

    # 接收优化后的目标与子任务约束；目标存入 input.goal，约束存入 input.constraint；goal 非空返回 True
    def receiveOptimizeInput(self, data: dict) -> bool:
        goal = data.get(AE_TARGET) if isinstance(data, dict) else None
        if goal is None and isinstance(data, str):
            goal = data
        goal = str(goal or "").strip()
        constraint = ""
        if isinstance(data, dict):
            constraint = str(data.get(AE_CONSTRAINT, "") or "").strip()
        if not goal:
            self.flow_complete("生成 '优化目标'，llm 未返回", AEFlowCompleteResult.error)
            return False
        if not constraint:
            self.flow_complete("生成 '约束条件'，llm 未返回", AEFlowCompleteResult.error)
            return False
        if self.input is not None:
            self.input.set_goal(goal)
            self.input.set_constraint(constraint)
        return True
