"""
AERoleBase - 角色 Flow 基类。

提供角色上下文 hook：role_brief（身份与能力范围）、flow_description / flow_complete_info（描述与完成信息）。
"""
import logging
from typing import Optional, Callable

from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AERoleType import AEAction

logger = logging.getLogger(__name__)

# action 固定功能描述（做什么，不针对问题）
ACTION_DESCRIPTIONS = {
    AEAction.clarify_role: "界定角色身份（title）与职责范围（responsibility）",
    AEAction.optimize_goal: "将原始问题转化为清晰、可执行、可验证的目标；原问题或目标不清晰时也可使用",
    AEAction.gather_context: "判定目标是否需要前置背景信息，需要则生成可独立完成的获取任务，不需要则跳过；目标本身可程序化直接完成的数据不在此获取",
    AEAction.execute_script: "编写并运行 python / shell / ruby 脚本完成可程序化执行的工作（查询、计算、调用 API、处理数据、转换文件等），产出 stdout",
    AEAction.decompose: "将目标拆解为互不重叠、合起来完整覆盖目标的最小可独立执行子任务",
    AEAction.verify: "在有子任务结果时验证其是否齐备、有效、覆盖原始目标，产出验证结论与缺口；无子任务结果时不适用",
    AEAction.complete: "汇总子结果并输出最终结论",
    AEAction.answer: "对问题直接给出回答",
}


class AERoleTargetFunction(AEFunctional):
    """根因生成目标回包功能性方法名。"""
    receiveTargetFromReason = "receiveTargetFromReason"


class AERoleCatalogFunction(AEFunctional):
    """action catalog 回包功能性方法名。"""
    receive_action_catalog = "receive_action_catalog"


class AERoleBase(AERole):
    """角色 Flow hook 基类：提供角色上下文 hook（role_brief / flow_description / flow_complete_info 等）。
    不聚合具体阶段能力——各能力 mixin 由 AEOrchestrator 显式继承。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # action catalog（LLM 为每个 action 生成针对当前目标的规则与范围）
        self._action_catalog: dict = {}
        # catalog 完成后的回调
        self._catalog_callback: Optional[Callable[[bool], None]] = None
        # target 生成完成后的回调
        self._target_callback: Optional[Callable[[bool], None]] = None

    # ==================== 角色上下文 hook（供 on_sub_flows_complete 调用）====================

    # 覆写：在基类基础上前置 [title]，不存在项不输出
    def flow_description(self) -> str:
        parts = []
        if self.title:
            parts.append(f"[{self.title}]")
        parts.append(super().flow_description())
        return "".join(parts)

    # 组装身份与能力范围描述
    def role_brief(self) -> str:
        parts = []
        if len(self.title) > 0:
            parts.append(f"身份：{self.title}")
        if len(self.responsibility) > 0:
            parts.append(f"能力范围：{self.responsibility}")
        if len(parts) == 0:
            return ""
        return "".join(parts)

    # 在基类 info 上补 deepth，供树形呈现
    def flow_complete_info(self) -> dict:
        info = super().flow_complete_info()
        info["deepth"] = self.deepth
        return info

    # ==================== 根因生成目标（born_action 子 flow 用）====================

    # 根据决策原因请求生成目标；completion（born_action）由 callback 驱动
    def requestTargetFromReason(self, callback: Optional[Callable[[bool], None]] = None) -> None:
        self._target_callback = callback
        reason = self.born_action.reason if self.born_action is not None else ""
        out_schema = self.generateFlowOutput(AERoleTargetFunction.receiveTargetFromReason, {AE_CONTENT: llm_generate("根据决策原因生成的单一明确可执行目标")})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            f"根据【决策原因】，生成当前目标的一个子目标——必须是子目标，且是一个明确的单体任务。目标任务由当前系统完成，不要询问用户。仅输出目标本身。\n"
            "\n"
            f"【决策原因】\n{reason}"
        )
        self.flow_send_request(payload)

    # 接收生成的目标，存入 input.goal；以 bool(goal) 调 callback 驱动 continuation
    def receiveTargetFromReason(self, data: dict) -> bool:
        goal = data.get(AE_CONTENT) if isinstance(data, dict) else None
        if goal is None and isinstance(data, str):
            goal = data
        if self.input is not None:
            self.input.set_goal(goal or "")
        logger.info("[%s][d=%s] 根因生成目标: goal=%s", self.title, self.deepth, self.input.get_goal() if self.input else "")
        success = bool(self.input.get_goal() if self.input else goal)
        if self._target_callback is not None:
            self._target_callback(success)
        return True

    # ==================== action catalog（LLM 为每个 action 生成针对当前目标的规则与范围）====================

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
        out_schema = self.generateFlowOutput(AERoleCatalogFunction.receive_action_catalog, catalog)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "请根据当前目标，为每个动作生成针对性的规则与范围描述，包含：\n"
            "- 可以做什么：该动作在当前目标下能执行的具体操作\n"
            "- 不可以做什么：该动作的职责边界与禁止事项\n"
            "- 选择规则：什么情况下应该选择该动作\n"
            "要求：必须为以下所有动作生成描述，不得遗漏任何一个。\n"
            f"每个动作的固定功能如下：\n{action_list}"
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
