"""DecomposeCapability - 任务拆解能力（独立 mixin，无父类）。

请求 LLM 将当前目标拆解为子任务列表，回包列表交调用方传入的回调处理。
由 AERole 继承使用；请求经 MRO 用 AERole/AEFlow 的 generateFlowOutput / flow_send_request / deepth。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class DecomposeCapabilityFunction(AEFunctional):
    """任务拆解回包功能性方法名。"""
    receive_decompose = "receive_decompose"


class DecomposeCapability:
    """任务拆解能力 mixin（无父类）：请求拆解，回包列表交回调处理。"""

    # 请求 LLM 拆解当前目标为子任务列表；回包列表交 callback 处理。
    # callback: 回包列表处理回调，接收任务列表（list[dict|str]）。
    def request_decompose(self, callback) -> None:
        self._decompose_callback = callback
        out_schema = self.generateFlowOutput(DecomposeCapabilityFunction.receive_decompose, [{
            "target": llm_generate("该原子性子任务的目标"),
            "reason": llm_generate("生成该目标的原因"),
        }])
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "根据当前目标拆解为二级子任务，每项含 target 与 reason。"
            "要求：\n"
            "- 每个子任务须为原子性任务，可独立完成；\n"
            "- 所有子任务并行、互不依赖，不得拆出有依赖关系的任务（有依赖的合并为一个）；\n"
            "- 当目标涉及多个主体时，每个主体须拆为独立的子任务；\n"
            "- 若当前目标已是原子任务、不可再拆解，返回空任务列表。"
        )
        self.flow_send_request(payload)

    # 接收任务列表，交 callback 处理
    def receive_decompose(self, data) -> bool:
        tasks = data if isinstance(data, list) else ([data] if isinstance(data, str) and data.strip() else [])
        cb = getattr(self, "_decompose_callback", None)
        if cb is not None:
            cb(tasks)
        return True
