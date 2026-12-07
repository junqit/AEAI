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

    # 以决策原因为依据，请求 LLM 生成获取必要背景信息的单一目标（无需则留空）
    def requestContextNeeded(self, action_result: ActionResult) -> None:
        out_schema = self.generateFlowOutput(AERoleGatherFunction.receiveContextNeeded, {
            "target": llm_generate("获取必要背景信息的单一明确目标（prompt）；无需则留空"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            f"根据【决策原因】，生成【第 {self.deepth - 1} 级目标】下的一个子目标（二级任务），用于获取其必需的前置信息。target 须更小更具体、系统可自行完成；不是完成上一级目标本身的任务；无需前置信息则留空。\n"
            "\n"
            "【决策原因】\n" + action_result.reason
        )
        self.flow_send_request(payload)

    # 接收背景确认；target 有值则派发子 flow（无 target 由 Orchestrator 覆写 flow_complete）
    def receiveContextNeeded(self, data: dict) -> bool:
        target = ""
        if isinstance(data, dict):
            target = str(data.get("target", "") or "").strip()
        sub = self._create_subflow(target)
        sub.on_flow_start()
        logger.info("[%s][d=%s] 已派发背景确认子 flow", self.title, self.deepth)
        return True

    # 背景确认结果由 receive_flow_complete 统一记录 subflow_result，不再需要 contextComplete 回调
