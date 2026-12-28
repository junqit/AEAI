"""AEActionCatalog - action catalog 能力 mixin。

LLM 根据【当前任务】 + 各 action 固定功能，为每个 action 生成针对【当前任务】的规则与范围
（必选条件 / 可以 / 不可以），供决策环节参考。catalog 幂等：已就绪则直接通知调用方（data=None）。
回包按调用方传入的 AEFunction 路由到调用方自己的接收方法。
"""
from common.AELLMEnums import AELLMDataType
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_placeholder
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from WorkFlows.FlowWork.AEFlowOutput import AEFlowCompleteResult
from Roles.RoleBase.AEAction.AEActionType import AEAction

logger = logging.getLogger(__name__)

# action 的适用条件（客观陈述，不针对具体问题）
ACTION_DESCRIPTIONS = {
    AEAction.clarify_role: "【必选】当前任务缺少执行主体或职责边界的界定，且该缺失会影响任务结果判定。",

    AEAction.optimize_goal: "【必选】当前任务表述含糊、含未定义标准或无法判定是否完成。",

    AEAction.gather_context: "【必选】执行当前任务所需的前置信息在上下文中缺失或不完整。",

    AEAction.parallel_decompose: "【必选】当前任务可分解为多个彼此无依赖、无先后顺序的部分。",

    AEAction.serial_decompose: "【必选】当前任务可分解为多个存在先后顺序、后一步依赖前一步产出的部分。",

    AEAction.execute_task: "【必选】当前上下文信息已足以解决当前任务，且该任务无法再拆解为更小子任务。",

    AEAction.complete: "【必选】当前任务所需的信息已全部在上下文中具备，且这些信息已构成对当前任务的完整回答。",
}

# 默认不开放、经 enable_action 启用后参与决策的 action 及其适用条件（不在 ACTION_DESCRIPTIONS 中）
ON_DEMAND_ACTION_DESCRIPTIONS = {
    AEAction.program_task: "【必选】当前任务可直接通过编写并运行程序完成。",
}

# 全部 action 的适用条件（默认表在前、按需启用表在后），供可用列表排序与 catalog 取文案
ALL_ACTION_DESCRIPTIONS = {**ACTION_DESCRIPTIONS, **ON_DEMAND_ACTION_DESCRIPTIONS}

class AEActionCatalog(AEFlowInfo):
    """action catalog 能力 mixin：为每个 action 生成针对【当前任务】的规则与范围，幂等就绪。
    回包按调用方 AEFunction 路由到调用方自己的接收方法；已就绪则直接通知（data=None）。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # action catalog（LLM 为每个 action 生成针对【当前任务】的规则与范围）
        self._action_catalog: dict = {}
        # 剩余可用 action（初始为全部默认行动，执行后移除，避免重复选择）
        self._remaining_actions: set = set(ACTION_DESCRIPTIONS)

    # 清除已生成的 action catalog，使下次 request_action_catalog 按当前目标重新生成
    def clear_action_catalog(self) -> None:
        self._action_catalog = {}

    # 当前可用的 action 列表（按 ALL_ACTION_DESCRIPTIONS 顺序筛出尚未移除的 _remaining_actions）
    def _available_actions(self) -> list:
        return [a for a in ALL_ACTION_DESCRIPTIONS if a in self._remaining_actions]

    # 标记 action 已执行，从可用集合移除
    def mark_action_used(self, action) -> None:
        self._remaining_actions.discard(action)

    # 启用默认不开放的 action（ON_DEMAND_ACTION_DESCRIPTIONS），加入可用集合
    def enable_action(self, action) -> None:
        self._remaining_actions.add(action)

    # 生成 action catalog：LLM 根据【当前任务】 + action 固定功能，生成每个 action 的规则与范围。
    # ae_function: 调用方接收方法的 AEFunctional（方法名）；已就绪则直接调 self.<ae_function>(None)，
    #   否则发请求，回包按 funcationkey 路由到 self.<ae_function>(data)。
    def request_action_catalog(self, ae_function: AEFunctional) -> None:
        actions = self._available_actions()
        # catalog 完整则跳过生成，直接通知调用方（data=None 表示已就绪）
        if len(self._action_catalog) == len(actions):
            logger.info("[%s][d=%s] action catalog 已就绪，跳过生成", self.ident[:8], self.deepth)
            getattr(self, ae_function)(None)
            return
        catalog = {a.value: llm_placeholder(AELLMDataType.string) for a in actions}
        out_schema = self.generateFlowOutput(ae_function, catalog)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        meanings = "\n".join(f"- {a.value}：{ALL_ACTION_DESCRIPTIONS[a]}" for a in actions)
        payload.add_user_message(
            "结合上下文与【当前任务】，为下列每个行动填写选择条件，每个行动独立填写。\n"
            "选择条件须写入当前任务的具体信息，且为可判定的客观描述。\n"
            "- 只写该行动自身，不引用、不比较其他行动。\n"
            "- 不判断是否适用，不下选择结论。\n"
            f"行动列表：\n{meanings}"
        )

        logger.info("[%s][d=%s] 生成 action catalog", self.ident[:8], self.deepth)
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
                           self.ident[:8], self.deepth, received, expected)
            return False
        logger.info("[%s][d=%s] action catalog 就绪（%d/%d）",
                    self.ident[:8], self.deepth, received, expected)
        return True
