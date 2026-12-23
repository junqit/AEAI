"""
AEActionAnswer - LLM 作答能力 mixin。

do_answer 为 action 入口（input 校验 + 错误完成闭环），请求经 AESummaryCapability.request_summary
（总结目标与结论能力）发出，回包 receive_summarize_result 经 MRO 来自 AESummaryCapability。
前置链路（角色信息/问题优化/角色选择/任务拆解）与 flow 编排由宿主 AEOrchestrator 承担。
"""
import logging

from Roles.RoleBase.Capability.AESummaryCapability import AESummaryCapability
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowOutput import AEFlowCompleteResult

logger = logging.getLogger(__name__)


class AEActionAnswer(AESummaryCapability):
    """LLM 作答能力 mixin：do_answer 为 action 入口，请求经 AESummaryCapability.request_summary。"""

    def do_answer(self) -> bool:
        if self.input is None or not self.input.get_target():
            logger.warning("[%s][d=%s] 生成 '回答'，llm 未返回，以错误完成本 flow 避免卡死", self.title, self.deepth)
            self.flow_complete("生成 '回答'，llm 未返回", AEFlowCompleteResult.error)
            return False
        self.request_summary(AEFunctional.receive_summarize_result)
        return True
