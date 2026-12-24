"""AEActionCatalog - action catalog 能力 mixin。

LLM 根据【当前任务】 + 各 action 固定功能，为每个 action 生成针对【当前任务】的规则与范围
（必选条件 / 可以 / 不可以），供决策环节参考。catalog 幂等：已就绪则直接通知调用方（data=None）。
回包按调用方传入的 AEFunction 路由到调用方自己的接收方法。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from WorkFlows.FlowWork.AEFlowOutput import AEFlowCompleteResult
from Roles.RoleBase.AEAction.AEActionType import AEAction

logger = logging.getLogger(__name__)

# action 必选条件与功能描述（必选条件在前，功能在后；客观陈述，不针对具体问题）
ACTION_DESCRIPTIONS = {
    AEAction.clarify_role: "【当前任务】需要角色与职责范围时必选；界定角色身份与职责范围",
    AEAction.optimize_goal: "【当前任务】表述不明确时必选；将【当前任务】转化为清晰、可执行、可验证的目标",
    AEAction.gather_context: "【当前任务】缺少必要信息时必选；判定并获取【当前任务】所需的前置信息",
    AEAction.parallel_decompose: "【当前任务】包含多个互不依赖的部分时必选；拆解为并行子任务",
    AEAction.serial_decompose: "【当前任务】包含多个存在先后顺序的步骤时必选；拆解为前后衔接的串行子任务",
    AEAction.execute_script: "【当前任务】为单一明确的程序化任务时必选；编写并运行脚本获取或处理数据",
    # AEAction.verify: "需要验证结论完整性时必选；验证已有结论是否完整回答原始目标",  # 暂禁用
    AEAction.complete: "已有上下文中的结果已满足【当前任务】时必选；汇总已有结果并输出最终结论",
    AEAction.answer: "【当前任务】无需额外处理即可直接回答时必选；对问题直接给出回答",
}


class AEActionCatalog(AEFlowInfo):
    """action catalog 能力 mixin：为每个 action 生成针对【当前任务】的规则与范围，幂等就绪。
    回包按调用方 AEFunction 路由到调用方自己的接收方法；已就绪则直接通知（data=None）。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # action catalog（LLM 为每个 action 生成针对【当前任务】的规则与范围）
        self._action_catalog: dict = {}
        # 已执行的 action（从可用列表排除，避免重复选择）
        self._used_actions: set = set()

    # 清除已生成的 action catalog，使下次 request_action_catalog 按当前目标重新生成
    def clear_action_catalog(self) -> None:
        self._action_catalog = {}

    # 当前可用的 action 列表（排除已执行的 _used_actions）
    def _available_actions(self) -> list:
        return [a for a in ACTION_DESCRIPTIONS if a not in self._used_actions]

    # 标记 action 已执行，从可用列表排除
    def mark_action_used(self, action) -> None:
        self._used_actions.add(action)

    # 生成 action catalog：LLM 根据【当前任务】 + action 固定功能，生成每个 action 的规则与范围。
    # ae_function: 调用方接收方法的 AEFunctional（方法名）；已就绪则直接调 self.<ae_function>(None)，
    #   否则发请求，回包按 funcationkey 路由到 self.<ae_function>(data)。
    def request_action_catalog(self, ae_function: AEFunctional) -> None:
        actions = self._available_actions()
        # catalog 完整则跳过生成，直接通知调用方（data=None 表示已就绪）
        if len(self._action_catalog) == len(actions):
            logger.info("[%s][d=%s] action catalog 已就绪，跳过生成", self.title, self.deepth)
            getattr(self, ae_function)(None)
            return
        catalog = {a.value: llm_generate(ACTION_DESCRIPTIONS[a]) for a in actions}
        out_schema = self.generateFlowOutput(ae_function, catalog)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "围绕【当前任务】，为 JSON 结构中的每个字段写两段描述：必选、不做，每个字段对应一个行动。\n"
            "\n"
            "要求：\n"
            "1. 必选写必须选择该行动的条件；不做写该行动不涉及、不负责、不应执行的内容。\n"
            "2. 只描述行动本身，不评价当前任务是否满足条件、是否需要或适合该行动。\n"
            "3. 每个行动独立描述，不引用其他行动，不比较优劣。\n"
            "4. 每个字段只写必选、不做两段内容，不写选择结果、推荐或总结。\n"
            f"行动包括 {len(actions)} 个，行动名 {' '.join(a.value for a in actions)}"
        )
        logger.info("[%s][d=%s] 生成 action catalog", self.title, self.deepth)
        self.flow_send_request(payload)

    # 填充 action catalog（有多少填多少，不完整也填充供决策参考）；完整返回 True，不完整返回 False
    def _apply_catalog_data(self, data) -> bool:
        if not isinstance(data, dict):
            data = {}
        actions = self._available_actions()
        expected = len(actions)
        received = sum(1 for a in actions if str(data.get(a.value, "") or "").strip())
        # 无论是否完整，都填充已有值（供决策参考）
        for action in actions:
            val = str(data.get(action.value, "") or "").strip()
            if val:
                self._action_catalog[action.value] = val
        if received == 0:
            self.flow_complete("生成 '行动规则'，llm 未返回", AEFlowCompleteResult.error)
            return False
        if received < expected:
            logger.warning("[%s][d=%s] action catalog 不完整：收到 %d/%d，使用部分 catalog",
                           self.title, self.deepth, received, expected)
            return False
        logger.info("[%s][d=%s] action catalog 就绪（%d/%d）",
                    self.title, self.deepth, received, expected)
        return True
