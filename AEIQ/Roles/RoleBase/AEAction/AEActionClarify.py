"""AEActionClarify - 角色信息能力 mixin：一次请求生成 title / responsibility。
title / responsibility 由本 mixin 自身定义与持有。"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_TITLE, AE_RESPONSIBILITY
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AEActionClarifyFunction(AEFunctional):
    """角色信息回包功能性方法名。"""
    receiveRoleInfomation = "receiveRoleInfomation"


class AEActionClarify(AEFlowInfo):
    """角色信息能力 mixin：一次请求生成 title / responsibility。title / responsibility 由本 mixin 自身定义与持有。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 角色身份与能力范围（由 receiveRoleInfomation 回包写入）
        self.title: str = ""
        self.responsibility: str = ""

    # 请求 LLM 生成 title / responsibility（一次请求），回包经 receiveRoleInfomation 写入
    def do_clarify(self, action_result: AEActionInfo) -> None:
        out_schema = self.generateFlowOutput(AEActionClarifyFunction.receiveRoleInfomation, {
            AE_TITLE: llm_generate("准确匹配该问题所需的解决角色名称"),
            AE_RESPONSIBILITY: llm_generate("该角色解决此问题的能力范围，明确能做什么、如何解决及职责边界，不含问题本身"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_system_message(
            "生成角色信息，包含两个字段：\n"
            "- title（工作名称）：准确匹配问题所需的解决角色名称\n"
            "- responsibility（职责范围）：解决此问题的能力，明确职责边界与禁止事项；客观、完整，不含问题本身"
        )
        user_question = self.input.get_content() if self.input else ""
        payload.add_user_message(f"问题：\n{user_question}")
        self.flow_send_request(payload)

    # 写入 title / responsibility；均非空返回 True，否则 False
    def receiveRoleInfomation(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        self.title = data.get(AE_TITLE, "") or ""
        self.responsibility = data.get(AE_RESPONSIBILITY, "") or ""
        if not self.title or not self.responsibility:
            return False
        logger.info(
            "[%s][d=%s] 角色信息就绪:\n"
            "========================================\n"
            "  title: %s\n  responsibility: %s\n"
            "========================================",
            self.title, self.deepth, self.title, self.responsibility,
        )
        return True
