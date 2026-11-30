"""AERoleGather - 背景确认能力 mixin。

以当前能力（title+responsibility）与确认目标（input.goal）判断是否需要背景确认：
  requestContextNeeded → receiveContextNeeded：请求 LLM 判定「需要 / 不需要」。
需要时派发一个新子 flow（AEOrchestrator）执行背景确认，并设 completeIdent=contextComplete；
子 flow 完成时由 contextComplete 接收结果并存入 flow_context.background，
再经 _orchestrate 推进主流程。不需要时直接 _orchestrate。
"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEFlowContext import ActionResult

logger = logging.getLogger(__name__)


class AERoleGatherFunction(AEFunctional):
    """背景确认回包功能性方法名。"""
    receiveContextNeeded = "receiveContextNeeded"


class AERoleGather(AERole):
    """背景确认能力 mixin：以能力+目标判定是否需要背景确认，需要则派发子 flow 执行背景确认（并行）。"""

    # 以决策原因为依据，请求 LLM 生成获取必要背景信息的单一目标（无需则留空）
    def requestContextNeeded(self, action_result: ActionResult) -> None:
        # SYSTEM 放角色身份（title+responsibility，不含铁律）
        system_parts = []
        if self.title:
            system_parts.append(f"身份：{self.title}")
        if self.responsibility:
            system_parts.append(f"能力范围：{self.responsibility}")
        messages = []
        if system_parts:
            messages.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: "".join(system_parts)})
        messages.append({
            AE_ROLE: AEConentRole.USER.value,
            AE_CONTENT: (
                "根据下方【决策原因】，生成一个系统可自行完成的单一目标以获取必要背景信息。\n"
                "要求：\n"
                "- 生成的 target 必须是【总目标】的子项（服务于总目标的分解或前置条件），不得脱离总目标\n"
                "- target 仅用于获取执行目标所需的前置参数或外部前提（目标之外的信息），须更小、更具体\n"
                "- target 必须是系统可自行完成的目标（通过脚本/API/技术手段获取），不得是疑问、提问或要求用户交互\n"
                "- 涉及用户上下文信息时，用技术手段获取，除需用户授权的权限问题外\n"
                "- 若目标本身已可通过脚本/API 程序化直接完成（如查询数据、调用接口、计算），不得将其本体数据当作背景再派生子任务，target 留空交由 execute_script 直接执行\n"
                "- 若问题所需信息已完整准确，target 留空\n"
                "\n"
                "【总目标】\n" + (self.input.get_target() if self.input is not None else "") + "\n\n"
                "【决策原因】\n" + action_result.reason
            ),
        })
        flow_out = self.generateFlowOutput(AERoleGatherFunction.receiveContextNeeded)
        flow_out.set_llm_out({
            "target": llm_generate("获取必要背景信息的单一明确目标（prompt）；无需则留空"),
        })
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=0.3)
        self.flow_send_llm_request(payload)

    # 接收背景确认；target 有值则派发子 flow，无值直接推进
    def receiveContextNeeded(self, data: dict) -> bool:
        target = ""
        if isinstance(data, dict):
            target = str(data.get("target", "") or "").strip()
        logger.info("[%s][d=%s] 背景确认需求判定: target=%s", self.title, self.deepth, target)
        if not target:
            return False  # 无 target，不需要背景确认；由 Orchestrator 覆写判断后 _orchestrate
        sub = self._create_subflow(target)
        sub.on_flow_start()
        logger.info("[%s][d=%s] 已派发背景确认子 flow", self.title, self.deepth)
        return True

    # 背景确认结果由 receive_flow_complete 统一记录 subflow_result，不再需要 contextComplete 回调
