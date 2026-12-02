"""AERoleComplete - 完成输出能力 mixin（收敛链 complete 阶段，终态）。

把最终结果写入 flow.output。结果优先级：synthesis > LLM 汇总 subflow_results > input.goal 兜底。
无 synthesis 时发 LLM 汇总所有 subflow 结果，回包直接 flow_complete（不回 _orchestrate）。
作为 mixin 混入 AEOrchestrator。
"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEFlowContext import ActionResult

logger = logging.getLogger(__name__)


class AERoleCompleteFunction(AEFunctional):
    """AERoleComplete 专属回包功能性方法名。"""
    receive_complete_synthesis = "receive_complete_synthesis"  # complete 无 synthesis 时 LLM 汇总回包


class AERoleComplete(AERole):
    """完成输出能力 mixin：把最终结果写入 flow.output。

    结果优先级：synthesis > LLM 汇总 subflow_results > input.goal 兜底。
    无 synthesis 时发 LLM 汇总所有 subflow 结果，回包直接 flow_complete（不回 _orchestrate）。
    """

    def requestComplete(self, action_result: ActionResult) -> None:
        """输出最终结果到 flow.output。有 subflow_results 则 LLM 汇总，否则 input.goal 兜底。"""
        if self.flow_context.has_subflow_results():
            # 发 LLM 汇总所有 subflow 结果，回包直接 flow_complete
            self._request_complete_synthesis()
            return
        # 无 subflow_results，input.goal 兜底
        logger.warning("[%s][d=%s] complete 无 subflow 结果，用 input 兜底",
                       self.title, self.deepth)
        result = self.input.get_target() if self.input is not None else ""
        self.flow_complete(
            {AE_IDENT: self.delegate.ident if self.delegate is not None else self.ident,
             AE_CONTENT: result},
        )

    # 无 synthesis 时，发 LLM 汇总所有 subflow 结果（flow_send_llm_request 自动加 subflow_results 到消息）
    def _request_complete_synthesis(self) -> None:
        messages = []
        role_brief = self.role_brief()
        if role_brief:
            messages.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: role_brief})
        messages.append({
            AE_ROLE: AEConentRole.USER.value,
            AE_CONTENT: "请综合以上所有信息，给出完整、连贯、直接回答目标的最终结论。",
        })
        flow_out = self.generateFlowOutput(AERoleCompleteFunction.receive_complete_synthesis)
        flow_out.set_llm_out({
            "synthesis": llm_generate("综合所有子任务结果与背景信息，给出最终结论"),
        })
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=0.5)
        logger.info("[%s][d=%s] complete 无 synthesis，请求 LLM 汇总 subflow 结果", self.title, self.deepth)
        self.flow_send_llm_request(payload)

    # LLM 汇总回包：直接 flow_complete（不回 _orchestrate）
    def receive_complete_synthesis(self, data: dict) -> bool:
        synthesis = ""
        if isinstance(data, dict):
            synthesis = str(data.get("synthesis", "") or "").strip()
        elif isinstance(data, str):
            synthesis = data.strip()
        if not synthesis:
            synthesis = self.input.get_target() if self.input is not None else ""
        logger.info("[%s][d=%s] complete LLM 汇总完成，输出结果", self.title, self.deepth)
        self.flow_complete(
            {AE_IDENT: self.delegate.ident if self.delegate is not None else self.ident,
             AE_CONTENT: synthesis},
        )
        return True
