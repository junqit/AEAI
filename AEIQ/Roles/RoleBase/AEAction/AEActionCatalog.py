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

# action 必选条件与功能描述（必选条件在前，功能在后；客观陈述，不针对具体问题）
ACTION_DESCRIPTIONS = {
    AEAction.clarify_role:
        "【适用】仅当当前任务缺少执行主体或职责边界的界定，且该缺失会影响任务结果判定时选择。"
        "【产出】执行主体的身份与职责范围的明确界定。",

    AEAction.optimize_goal:
        "【适用】仅当当前任务表述含糊、含未定义标准或无法判定是否完成时选择。"
        "【产出】对当前任务目标的清晰、可执行、可验证的表述。",

    AEAction.gather_context:
        "【适用】仅当执行当前任务所需的前置信息在上下文中缺失或不完整时选择。"
        "【产出】当前任务所需的前置信息；若信息无法获取，产出明确的缺失说明。",

    AEAction.parallel_decompose:
        "【适用】仅当当前任务可分解为多个彼此无依赖、无先后顺序的部分时选择。"
        "【产出】一组彼此无依赖的部分及其所需信息与将产出的信息。",

    AEAction.serial_decompose:
        "【适用】仅当当前任务可分解为多个存在先后顺序、后一步依赖前一步产出的部分时选择。"
        "【产出】一组按先后顺序衔接的部分及其所需信息与将产出的信息。",

    AEAction.execute_script:
        "【适用】仅当当前任务为单一明确、可程序化完成的任务，且执行所需信息已完整准确时选择。"
        "【产出】脚本运行所得的数据或处理结果；若运行失败，产出失败原因。",

    # AEAction.verify:
    #     "【适用】仅当存在待校验的结论或待校验的信息集合时选择。"
    #     "【产出】校验结论及不通过项说明。",

    AEAction.complete:
        "【适用】仅当当前任务所需的信息已全部在上下文中具备，且这些信息已构成对当前任务的完整回答时选择。"
        "【产出】对当前任务已有信息的汇总与最终结论。",

    AEAction.answer:
        "【适用】仅当当前任务无需额外处理，且执行所需信息已在上下文中完整准确存在时选择。"
        "【产出】对当前任务的直接回答。",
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
        catalog = {a.value: llm_placeholder(AELLMDataType.string) for a in actions}
        out_schema = self.generateFlowOutput(ae_function, catalog)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        meanings = "\n".join(f"- {a.value}：{ACTION_DESCRIPTIONS[a]}" for a in actions)
        payload.add_user_message(
            "围绕【当前任务】为下列每个行动，独立填写该行动自身的两项属性。\n"
            "1. 适用条件：该行动被选择时所依据的客观条件，只描述条件本身。\n"
            "2. 结果形态：该行动执行后所产出的结果，只描述结果本身。\n"
            "填写规则：\n"
            "- 每条只描述该行动自身，不引用、不比较、不涉及任何其他行动。\n"
            "- 只写属性，不判断该行动对当前任务是否适用，不下选择结论，不写“必须”“应该”等选择性措辞。\n"
            "- 条件与结果均为可判定的客观描述，不含模糊限定词。\n"
            f"字段含义：\n{meanings}"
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
