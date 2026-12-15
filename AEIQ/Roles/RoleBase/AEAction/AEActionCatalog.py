"""AEActionCatalog - action catalog 能力 mixin。

LLM 根据当前目标 + 各 action 固定功能，为每个 action 生成针对当前目标的规则与范围
（选用条件 / 可以 / 不可以），供决策环节参考。catalog 幂等：已就绪则直接通知调用方（data=None）。
回包按调用方传入的 AEFunction 路由到调用方自己的接收方法。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from Roles.RoleBase.AEAction.AEActionType import AEAction

logger = logging.getLogger(__name__)

# action 固定功能描述（做什么，不针对问题）
ACTION_DESCRIPTIONS = {
    AEAction.clarify_role: "界定角色身份与职责范围；角色未界定时选用",
    AEAction.optimize_goal: "将目标转化为清晰、可执行、可验证的目标；目标不清晰或不可执行时选用",
    AEAction.gather_context: "判定并获取目标所需的前置背景信息；目标缺少必要背景信息时选用",
    AEAction.execute_script: "编写并运行脚本完成可程序化的工作；需要程序化获取或处理数据时选用",
    AEAction.decompose: "将目标拆解为互不依赖、可并行执行的子任务；目标可拆解为多个独立子任务时选用",
    # AEAction.verify: "验证已有结论是否完整回答原始目标；需要验证结论完整性时选用",  # 暂禁用
    AEAction.complete: "汇总已有结果并输出最终结论；所有子任务完成、目标已达成时选用",
    AEAction.answer: "对问题直接给出回答；目标可直接回答、无需拆解或脚本时选用",
}


class AEActionCatalog(AEFlowInfo):
    """action catalog 能力 mixin：为每个 action 生成针对当前目标的规则与范围，幂等就绪。
    回包按调用方 AEFunction 路由到调用方自己的接收方法；已就绪则直接通知（data=None）。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # action catalog（LLM 为每个 action 生成针对当前目标的规则与范围）
        self._action_catalog: dict = {}

    # 生成 action catalog：LLM 根据当前目标 + action 固定功能，生成每个 action 的规则与范围。
    # ae_function: 调用方接收方法的 AEFunctional（方法名）；已就绪则直接调 self.<ae_function>(None)，
    #   否则发请求，回包按 funcationkey 路由到 self.<ae_function>(data)。
    def request_action_catalog(self, ae_function: AEFunctional) -> None:
        # catalog 完整则跳过生成，直接通知调用方（data=None 表示已就绪）
        if len(self._action_catalog) == len(AEAction):
            logger.info("[%s][d=%s] action catalog 已就绪，跳过生成", self.title, self.deepth)
            getattr(self, ae_function)(None)
            return
        action_list = "\n".join(f"- {a.value}：{ACTION_DESCRIPTIONS[a]}" for a in AEAction)
        catalog = {a.value: llm_generate(f"{a.value} 针对当前目标的规则与范围") for a in AEAction}
        out_schema = self.generateFlowOutput(ae_function, catalog)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "根据当前目标，结合各动作的功能与选用时机，客观说明每个动作在当前目标下的适用性：\n"
            "- 选用条件：当前目标下选用该动作的具体条件\n"
            "- 可以：当前目标下该动作适用的方面\n"
            "- 不可以：当前目标下该动作不适用的方面\n"
            "须覆盖全部动作，逐一生成，不得遗漏。\n"
            f"各动作的功能与选用时机如下：\n{action_list}"
        )
        logger.info("[%s][d=%s] 生成 action catalog", self.title, self.deepth)
        self.flow_send_request(payload)

    # 填充 action catalog（有多少填多少，不完整也填充供决策参考）；完整返回 True，不完整返回 False
    def _apply_catalog_data(self, data) -> bool:
        if not isinstance(data, dict):
            data = {}
        expected = len(AEAction)
        received = sum(1 for a in AEAction if str(data.get(a.value, "") or "").strip())
        # 无论是否完整，都填充已有值（供决策参考）
        for action in AEAction:
            val = str(data.get(action.value, "") or "").strip()
            if val:
                self._action_catalog[action.value] = val
        if received < expected:
            logger.warning("[%s][d=%s] action catalog 不完整：收到 %d/%d，使用部分 catalog",
                           self.title, self.deepth, received, expected)
            return False
        logger.info("[%s][d=%s] action catalog 就绪（%d/%d）",
                    self.title, self.deepth, received, expected)
        return True
