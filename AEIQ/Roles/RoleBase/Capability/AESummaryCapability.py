"""AESummaryCapability - 总结目标与结论能力 mixin（继承 AEFlowInfo）。

请求 LLM 将【当前任务】与回答结论融合为准确连贯的表述；回包 receive_summarize_result
取 content 直接 flow_complete。由 AERole/action 继承使用；generateFlowOutput/deepth 经
AEFlowInfo 自持，flow_send_request 经 MRO 用 AEFlow。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload
from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT, AEFlowInfo, DEFAULT_DEEPTH
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class AESummaryCapability(AEFlowInfo):
    """总结目标与结论能力 mixin：请求 LLM 将任务与结论融合为准确连贯表述，回包完成 flow。"""

    # 请求 LLM 作答；回包按 ae_function 路由到调用方自己的接收方法。
    # result_context 为已有结果（如脚本执行输出）时，LLM 据其总结，不罗列、不编造。
    # deepth == DEFAULT_DEEPTH 为顶层（回答给用户看，自然语言易读）；否则为子任务（给 LLM 看，数据保真）。
    def request_summary(self, ae_function: AEFunctional, result_context: str = "") -> None:
        out_schema = self.generateFlowOutput(ae_function, self.output.out_schema)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.7)
        if self.deepth == DEFAULT_DEEPTH:
            content_spec = "结论性表述，准确连贯；自然语言，易于阅读"
        else:
            content_spec = "结论性表述，准确连贯；结果数据如实照搬，不脱敏、不篡改、不重写，完整、无丢失"
        user_msg = f"根据【当前任务】得出结论。\ncontent 字段：{content_spec}。"
        if result_context:
            user_msg += f"\n\n已有结果：\n{result_context}"
        payload.add_user_message(user_msg)
        self.flow_send_request(payload)

    # 作答/汇总结果回包：最终结论，直接完成 flow
    def receive_summarize_result(self, data: dict) -> bool:
        answer = ""
        if isinstance(data, dict):
            answer = data.get(AE_CONTENT, "") or ""
        elif isinstance(data, str):
            answer = data
        self.flow_complete(answer)
        return True
