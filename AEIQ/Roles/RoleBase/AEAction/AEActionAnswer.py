"""
AEActionAnswer - LLM 作答能力 mixin。

仅提供 LLM 直接作答能力（do_answer）；前置链路（角色信息/问题优化/角色选择/任务拆解）
与 flow 编排由宿主 AEOrchestrator 承担。作为 mixin 混入 AEOrchestrator，回包方法落在宿主实例上
（AEFlowInfo 回包按方法名派发，经宿主 self 解析）。回包经基类 receive_summarize_result 完成本 flow。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT, AE_IDENT, DEFAULT_DEEPTH
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from WorkFlows.FlowWork.AEFlowOutput import AEFlowCompleteResult

logger = logging.getLogger(__name__)


class AEActionAnswer(AEFlowInfo):
    """LLM 作答能力 mixin：仅 do_answer。前置链路与编排由宿主（AEOrchestrator）承担。"""

    # 请求 LLM 作答；生成 '回答'，llm 未返回则错误完成闭环。
    def do_answer(self) -> bool:
        if self.input is None or not self.input.get_target():
            logger.warning("[%s][d=%s] 生成 '回答'，llm 未返回，以错误完成本 flow 避免卡死", self.title, self.deepth)
            self.flow_complete("生成 '回答'，llm 未返回", AEFlowCompleteResult.error)
            return False
        if self.deepth == DEFAULT_DEEPTH:
            content_spec = "结论性表述，准确连贯；自然语言，易于阅读"
        else:
            content_spec = "【当前任务】与已有结果融合为最终准确连贯的结论；与【当前任务】直接相关的信息与数据，相关数据值如实照搬，不脱敏、不篡改、不重写，完整、无丢失"
        # 输出结构沿用 flow 自身的 out_schema，只把 content 字段的说明换成对结论的要求
        out_data = dict(self.output.out_schema)
        if AE_CONTENT in out_data:
            out_data[AE_CONTENT] = llm_generate(content_spec)
        out_schema = self.generateFlowOutput(AEFunctional.receive_summarize_result, out_data)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.7)
        payload.add_user_message("根据【当前任务】作答。")
        self.flow_send_request(payload)
        return True

    # 作答/汇总结果回包：最终结论，直接完成 flow
    def receive_summarize_result(self, data: dict) -> bool:
        answer = ""
        if isinstance(data, dict):
            answer = data.get(AE_CONTENT, "") or ""
        elif isinstance(data, str):
            answer = data
        self.flow_complete(answer)
        return True
