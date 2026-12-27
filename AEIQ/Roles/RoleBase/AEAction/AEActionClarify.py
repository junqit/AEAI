"""AEActionClarify - 角色信息能力 mixin：一次请求生成一段角色信息，保存在 task_role；为空以错误完成本 flow。"""
from common.AELLMEnums import AELLMDataType
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_placeholder
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from WorkFlows.FlowWork.AEFlowOutput import AEFlowCompleteResult
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AEActionClarifyFunction(AEFunctional):
    """角色信息回包功能性方法名。"""
    receiveRoleInfomation = "receiveRoleInfomation"


class AEActionClarify(AEFlowInfo):
    """角色信息能力 mixin：一次请求生成一段角色信息（角色身份、能力范围与禁止事项），保存在 task_role。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 任务角色：LLM 生成的角色信息（由 receiveRoleInfomation 回包写入）
        self.task_role: str = ""

    # 请求 LLM 根据【当前任务】生成角色信息（一次请求，输出为一段文本），回包经 receiveRoleInfomation 写入 task_role
    def do_clarify(self, action_result: AEActionInfo) -> None:
        out_schema = self.generateFlowOutput(AEActionClarifyFunction.receiveRoleInfomation, llm_placeholder(AELLMDataType.string))
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "根据【当前任务】生成解决【当前任务】的角色信息。\n"
            "填写内容：一段完整表述，说明当前 LLM 的角色是什么，包括角色身份、能力范围与禁止事项；"
            "客观、完整，内容不包含【当前任务】本身。"
        )
        self.flow_send_request(payload)

    # 接收角色信息（一段文本）：非空则写入 task_role，返回 True；为空以错误完成本 flow，返回 False
    def receiveRoleInfomation(self, data) -> bool:
        role_info = str(data or "").strip()
        if not role_info:
            self.flow_complete("生成 '角色信息'，llm 未返回", AEFlowCompleteResult.error)
            return False
        self.task_role = role_info
        logger.info(
            "[%s][d=%s] 角色信息就绪:\n"
            "========================================\n"
            "%s\n"
            "========================================",
            self.ident[:8], self.deepth, role_info,
        )
        return True
