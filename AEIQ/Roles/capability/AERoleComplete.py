"""AERoleComplete - 完成输出能力 mixin（收敛链 complete 阶段，终态）。

把最终结果写入 flow.output。LLM 编排决策选 complete 时，把历次 LLM 交互（llm_history）
与所有 subflow 结果交 LLM 汇总，回包直接 flow_complete（不回 _orchestrate）；synthesis 空
则 input.goal 兜底。作为 mixin 混入 AEOrchestrator。
"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
from Roles.RoleBase.AERole import AERole
from WorkFlows.FlowWork.AEFlowContext import ActionResult

logger = logging.getLogger(__name__)


class AERoleCompleteFunction(AEFunctional):
    """AERoleComplete 专属回包功能性方法名。"""
    receive_complete_synthesis = "receive_complete_synthesis"  # complete LLM 汇总回包


class AERoleComplete(AERole):
    """完成输出能力 mixin：把最终结果写入 flow.output。

    LLM 判定 complete 时发 LLM 汇总（flow_send_request 自动加 llm_history + subflow_results），
    回包直接 flow_complete（不回 _orchestrate）；synthesis 空 input.goal 兜底。
    """

    def requestComplete(self, action_result: ActionResult) -> None:
        """输出最终结果到 flow.output。LLM 判定 complete：发 LLM 汇总（llm_history + subflow 结果），synthesis 空兜底。"""
        # 发 LLM 汇总历次交互 + subflow 结果（flow_send_request 自动加 llm_history + subflow_results 到消息）
        # synthesis 空 input.goal 兜底在 receive_complete_synthesis
        flow_out = self.generateFlowOutput(AERoleCompleteFunction.receive_complete_synthesis)
        flow_out.set_out_data({
            "synthesis": llm_generate("综合历次 LLM 交互与所有子任务结果，给出最终结论"),
        })
        payload = AELLMPayload(out_schema=flow_out.out_schema, deepth=self.deepth, temperature=0.5)
        role_brief = self.role_brief()
        if role_brief:
            payload.add_system_message(role_brief)
        payload.add_user_message("请综合以上所有信息，给出完整、连贯、直接回答目标的最终结论。")
        logger.info("[%s][d=%s] 请求 LLM 汇总（llm_history + subflow 结果）", self.title, self.deepth)
        self.flow_send_request(payload)

    # LLM 汇总回包：直接 flow_complete（不回 _orchestrate）；synthesis 空 input.goal 兜底
    def receive_complete_synthesis(self, data: dict) -> bool:
        synthesis = ""
        if isinstance(data, dict):
            synthesis = str(data.get("synthesis", "") or "").strip()
        elif isinstance(data, str):
            synthesis = data.strip()
        if not synthesis:
            logger.warning("[%s][d=%s] LLM 汇总为空，用 input 兜底",
                           self.title, self.deepth)
            synthesis = self.input.get_target() if self.input is not None else ""
        else:
            logger.info("[%s][d=%s] LLM 汇总完成，输出结果", self.title, self.deepth)
        self.flow_complete(
            {AE_IDENT: self.delegate.ident if self.delegate is not None else self.ident,
             AE_CONTENT: synthesis},
        )
        return True
