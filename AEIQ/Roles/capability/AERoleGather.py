"""AERoleGather - 背景确认能力 mixin。

以当前能力（title+responsibility）与确认目标（input.goal）判断是否需要背景确认：
  requestContextNeeded → receiveContextNeeded：请求 LLM 判定「需要 / 不需要」。
需要时派发一个新子 flow（AEOrchestrator）执行背景确认，并设 completeIdent=contextComplete；
子 flow 完成时由 contextComplete 接收结果并存入 flow_context.background，
再经 _orchestrate 推进主流程。不需要时直接 _orchestrate。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from WorkFlows.FlowWork.AEFlowContext import ActionResult

logger = logging.getLogger(__name__)


class AERoleGatherFunction(AEFunctional):
    """背景确认回包功能性方法名。"""
    receiveContextNeeded = "receiveContextNeeded"


class AERoleGather(AERole):
    """背景确认能力 mixin：以能力+目标判定是否需要背景确认，需要则派发子 flow 执行背景确认（并行）。"""

    # gather_context：目标已由 requestTargetFromReason 生成，直接进入 action catalog 编排（LLM 决策怎么获取）
    def requestContextNeeded(self, action_result: ActionResult) -> None:
        self._init_action_catalog()

    # 背景确认结果由 receive_flow_complete 统一记录 subflow_result，不再需要 contextComplete 回调
