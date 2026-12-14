"""AEActionCatalog - action catalog 能力 mixin。

LLM 根据当前目标 + 各 action 固定功能，为每个 action 生成针对当前目标的规则与范围
（可以 / 不可以 / 选用条件），供决策环节参考。catalog 幂等：已就绪则跳过生成。
"""
import logging
from typing import Optional, Callable

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from Roles.RoleBase.AEAction.AEActionType import AEAction

logger = logging.getLogger(__name__)

# action 固定功能描述（做什么，不针对问题）
ACTION_DESCRIPTIONS = {
    AEAction.clarify_role: "界定角色身份与职责范围",
    AEAction.optimize_goal: "将原始问题转化为清晰、可执行、可验证的目标；原问题或目标不清晰时也可使用",
    AEAction.gather_context: "判定目标是否需要前置背景信息，需要则生成可独立完成的获取任务，不需要则跳过",
    AEAction.execute_script: "编写并运行脚本完成可程序化执行的工作",
    AEAction.decompose: "将目标拆解为互不重叠、合起来完整覆盖目标的最小可独立执行子任务",
    AEAction.verify: "验证已有结论是否完整回答原始目标，产出验证结论与缺口",
    AEAction.complete: "汇总已有结果并输出最终结论",
    AEAction.answer: "对问题直接给出回答",
}


class AEActionCatalogFunction(AEFunctional):
    """action catalog 回包功能性方法名。"""
    receive_action_catalog = "receive_action_catalog"


class AEActionCatalog(AEFlowInfo):
    """action catalog 能力 mixin：为每个 action 生成针对当前目标的规则与范围，幂等就绪。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # action catalog（LLM 为每个 action 生成针对当前目标的规则与范围）
        self._action_catalog: dict = {}
        # catalog 完成后的回调
        self._catalog_callback: Optional[Callable[[bool], None]] = None

    # 生成 action catalog：LLM 根据当前目标 + action 固定功能，生成每个 action 的规则与范围
    # callback: catalog 完成后调用，参数为是否成功
    def request_action_catalog(self, callback: Callable[[bool], None] = None) -> None:
        self._catalog_callback = callback
        # catalog 完整（所有 action 均有值）则跳过生成；空/不完整说明未生成，继续请求
        if len(self._action_catalog) == len(AEAction):
            logger.info("[%s][d=%s] action catalog 已就绪，跳过生成", self.title, self.deepth)
            if callback is not None:
                callback(True)
            return
        action_list = "\n".join(f"- {a.value}：{ACTION_DESCRIPTIONS[a]}" for a in AEAction)
        catalog = {a.value: llm_generate(f"{a.value} 针对当前目标的规则与范围") for a in AEAction}
        out_schema = self.generateFlowOutput(AEActionCatalogFunction.receive_action_catalog, catalog)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "请根据当前目标，为每个动作逐项说明：\n"
            "- 可以：……\n"
            "- 不可以：……\n"
            "- 选用条件：……\n"
            "必须覆盖全部动作，逐一生成，不得遗漏。\n"
            f"各动作的固定功能如下：\n{action_list}"
        )
        logger.info("[%s][d=%s] 生成 action catalog", self.title, self.deepth)
        self.flow_send_request(payload)

    # action catalog 回包：先判断数量，数量够再填充；不完整则重新生成，完整则回调
    def receive_action_catalog(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        expected = len(AEAction)
        received = sum(1 for a in AEAction if str(data.get(a.value, "") or "").strip())
        if received < expected:
            logger.warning("[%s][d=%s] action catalog 不完整：收到 %d/%d，重新生成",
                           self.title, self.deepth, received, expected)
            self.request_action_catalog(self._catalog_callback)
            return True
        for action in AEAction:
            self._action_catalog[action.value] = str(data.get(action.value, "") or "").strip()
        logger.info("[%s][d=%s] action catalog 就绪（%d/%d）",
                    self.title, self.deepth, received, expected)
        if self._catalog_callback is not None:
            self._catalog_callback(True)
        return True
