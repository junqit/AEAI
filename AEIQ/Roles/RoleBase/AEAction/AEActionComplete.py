"""AEActionComplete - 完成输出能力 mixin（收敛链 complete 阶段，终态）。

把最终结果写入 flow.output。LLM 编排决策选 complete 时，把历次 LLM 交互（llm_history）
与所有 subflow 结果交 LLM 汇总，回包直接 flow_complete（不回 orchestrate）；synthesis 空
则 input.goal 兜底。作为 mixin 混入 AEOrchestrator。
"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT, DEFAULT_DEEPTH
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from WorkFlows.FlowWork.AEFlowOutput import AEFlowCompleteResult

logger = logging.getLogger(__name__)


class AEActionCompleteFunction(AEFunctional):
    """AEActionComplete 专属回包功能性方法名。"""
    receive_complete_synthesis = "receive_complete_synthesis"  # complete LLM 汇总回包


class AEActionComplete(AEFlowInfo):
    """完成输出能力 mixin：把最终结果写入 flow.output。

    LLM 判定 complete 时发 LLM 汇总（flow_send_request 自动加 llm_history + subflow_results），
    回包直接 flow_complete（不回 orchestrate）；synthesis 空 input.goal 兜底。
    """

    def do_complete(self) -> None:
        """输出最终结果到 flow.output。LLM 判定 complete：发 LLM 汇总（llm_history + subflow 结果），synthesis 空兜底。"""
        # 发 LLM 汇总历次交互 + subflow 结果（flow_send_request 自动加 llm_history + subflow_results 到消息）
        # synthesis 空 input.goal 兜底在 receive_complete_synthesis
        out_schema = self.generateFlowOutput(AEActionCompleteFunction.receive_complete_synthesis, {
            "synthesis": llm_generate("综合已有上下文与所有任务结果，给出最终结论"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.5)
        if self.deepth == DEFAULT_DEEPTH:
            payload.add_user_message(
                "输出【当前任务】的结果。\n"
                "synthesis 字段：【当前任务】与所得结果融合为最终准确连贯的结论；基于既有事实，不联想臆测；用自然语言表述，连贯、结构清晰，易于阅读理解；不含过程性表述。"
            )
        else:
            payload.add_user_message(
                "根据【当前任务】与已有结果，汇总为完整结论。\n"
                "synthesis 字段：【当前任务】与已有结果融合为最终准确连贯的结论；与【当前任务】直接相关的信息与数据，相关数据值如实照搬，不脱敏、不篡改、不重写，完整、无丢失。"
            )
        logger.info("[%s][d=%s] 请求 LLM 汇总（llm_history + subflow 结果）", self.title, self.deepth)
        self.flow_send_request(payload)

    # LLM 汇总回包：直接 flow_complete（不回 orchestrate）；synthesis 空 input.goal 兜底
    def receive_complete_synthesis(self, data: dict) -> bool:
        synthesis = ""
        if isinstance(data, dict):
            synthesis = str(data.get("synthesis", "") or "").strip()
        elif isinstance(data, str):
            synthesis = data.strip()
        if not synthesis:
            self.flow_complete("生成 '任务结果'，llm 未返回", AEFlowCompleteResult.error)
            return True
        self.flow_complete(synthesis)
        return True
