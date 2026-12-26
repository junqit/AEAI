"""AESerialCapability - 串行任务拆解能力 mixin（继承 AEFlowInfo）。

请求 LLM 将【当前任务】拆解为一组有序、前后衔接的串行子任务，按序执行以完成任务目标。
每个子任务的输出作为下一步的输入；回包按调用方传入的 AEFunction（funcationkey）路由到调用方自己的接收方法。
由 AERole 继承使用；generateFlowOutput/deepth 经 AEFlowInfo 自持，flow_send_request 经 MRO 用 AEFlow。
"""
from common.AELLMEnums import AELLMDataType
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_placeholder
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo

logger = logging.getLogger(__name__)


class AESerialCapability(AEFlowInfo):
    """串行任务拆解能力 mixin（继承 AEFlowInfo）：请求拆解为有序串行子任务，按序执行。"""

    # 请求 LLM 将【当前任务】拆解为有序串行子任务列表；回包按 ae_function 路由到调用方自己的接收方法。
    # ae_function: 调用方接收方法的 AEFunctional（方法名），回包经 funcationkey 路由到 self.<ae_function>。
    def request_serial(self, ae_function: AEFunctional) -> None:
        out_schema = self.generateFlowOutput(ae_function, [{
            "target": llm_placeholder(AELLMDataType.string),
            "reason": llm_placeholder(AELLMDataType.string),
        }])
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "将【当前任务】拆解为一组有序、前后衔接的串行子任务，按序执行以完成任务目标，每个子任务的输出作为下一步的输入。\n"
            "按执行顺序填写子任务列表，每个子任务必须填写以下两个字段，缺一不可：\n"
            "- target：该子任务的目标\n"
            "- reason：该步骤的作用，以及与前后步骤的衔接"
        )
        self.flow_send_request(payload)
