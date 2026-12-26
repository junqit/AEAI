"""AEActionClarify - 角色信息能力 mixin：一次请求生成 title / responsibility。
title / responsibility 由本 mixin 自身定义与持有。"""
from common.AELLMEnums import AELLMDataType
import logging

from WorkFlows.FlowWork.AEFlowKeys import AE_TITLE, AE_RESPONSIBILITY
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
    """角色信息能力 mixin：一次请求生成 title / responsibility。title / responsibility 由本 mixin 自身定义与持有。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 角色身份与能力范围（由 receiveRoleInfomation 回包写入）
        self.title: str = ""
        self.responsibility: str = ""

    # 请求 LLM 生成 title / responsibility（一次请求），回包经 receiveRoleInfomation 写入
    def do_clarify(self, action_result: AEActionInfo) -> None:
        out_schema = self.generateFlowOutput(AEActionClarifyFunction.receiveRoleInfomation, {
            AE_TITLE: llm_placeholder(AELLMDataType.string),
            AE_RESPONSIBILITY: llm_placeholder(AELLMDataType.string),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "根据【当前任务】生成角色信息。\n"
            "必须填写以下两个字段，缺一不可：\n"
            "- title：角色身份，准确匹配【当前任务】所需的角色身份\n"
            "- responsibility：职责范围，解决【当前任务】的职责范围，明确职责边界与禁止事项；客观、完整，不含【当前任务】本身"
        )
        self.flow_send_request(payload)

    # 写入 title / responsibility；均非空返回 True，否则 False
    def receiveRoleInfomation(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        self.title = data.get(AE_TITLE, "") or ""
        self.responsibility = data.get(AE_RESPONSIBILITY, "") or ""
        if not self.title:
            self.flow_complete("生成 '角色身份'，llm 未返回", AEFlowCompleteResult.error)
            return False
        if not self.responsibility:
            self.flow_complete("生成 '职责范围'，llm 未返回", AEFlowCompleteResult.error)
            return False
        logger.info(
            "[%s][d=%s] 角色信息就绪:\n"
            "========================================\n"
            "  title: %s\n  responsibility: %s\n"
            "========================================",
            self.title, self.deepth, self.title, self.responsibility,
        )
        return True
