"""AESummaryCapability - 总结目标与结论能力 mixin（继承 AEFlowInfo）。

请求 LLM 将【当前任务】与回答结论融合为准确连贯的表述；回包 receive_summarize_result
取 content 直接 flow_complete。由 AERole/action 继承使用；generateFlowOutput/deepth 经
AEFlowInfo 自持，flow_send_request 经 MRO 用 AEFlow。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload
from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT, AEFlowInfo
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class AESummaryCapability(AEFlowInfo):
    """总结目标与结论能力 mixin：请求 LLM 将任务与结论融合为准确连贯表述，回包完成 flow。"""

    # 请求 LLM 作答；回包按 ae_function 路由到调用方自己的接收方法。
    def request_summary(self, ae_function: AEFunctional) -> None:
        out_schema = self.generateFlowOutput(ae_function, self.output.out_schema)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.7)
        payload.add_user_message("根据【当前任务】，直接回答上述问题。\ncontent 字段：对【当前任务】的回答；任务描述与回答结论融合为准确连贯的表述。")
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
