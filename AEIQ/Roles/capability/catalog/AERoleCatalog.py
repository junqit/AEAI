"""AERoleCatalog - action catalog 能力 mixin。

LLM 根据当前目标 + action 固定功能，生成每个 action 的规则与范围（针对目标）。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AERoleType import AEAction

logger = logging.getLogger(__name__)


class AERoleCatalogFunction(AEFunctional):
    """action catalog 回包功能性方法名。"""
    receive_action_catalog = "receive_action_catalog"


class AERoleCatalog(AERole):
    """action catalog 能力 mixin：LLM 为每个 action 生成针对当前目标的规则与范围。"""

    # action 固定功能描述（做什么，不针对问题）
    ACTION_DESCRIPTIONS = {
        AEAction.clarify_role: "界定角色身份（title）与职责范围（responsibility）",
        AEAction.optimize_goal: "将原始问题转化为清晰、可执行、可验证的目标；原问题或目标不清晰时也可使用",
        AEAction.gather_context: "判定目标是否需要前置背景信息，需要则生成可独立完成的获取任务，不需要则跳过；目标本身可程序化直接完成的数据不在此获取",
        AEAction.execute_script: "编写并运行 python / shell / ruby 脚本完成可程序化执行的工作（查询、计算、调用 API、处理数据、转换文件等），产出 stdout",
        AEAction.decompose: "将目标拆解为互不重叠、合起来完整覆盖目标的最小可独立执行子任务",
        AEAction.verify: "在有子任务结果时验证其是否齐备、有效、覆盖原始目标，产出验证结论与缺口；无子任务结果时不适用",
        AEAction.complete: "汇总子结果并输出最终结论",
        AEAction.answer: "对可直接推理作答的问题给出结论，不限于简单问题",
    }

    # 生成 action catalog：LLM 根据当前目标 + action 固定功能，生成每个 action 的规则与范围
    def _init_action_catalog(self) -> None:
        target = self.input.get_target() if self.input is not None else ""
        action_list = "\n".join(f"- {a.value}：{self.ACTION_DESCRIPTIONS[a]}" for a in AEAction)
        catalog = {a.value: llm_generate(f"{a.value} 针对当前目标的规则与范围") for a in AEAction}
        out_schema = self.generateFlowOutput(AERoleCatalogFunction.receive_action_catalog, catalog)
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_system_message(
            "根据目标，为每个动作生成针对性的规则与范围描述，包含：\n"
            "- 可以做什么：该动作在当前目标下能执行的具体操作\n"
            "- 不可以做什么：该动作的职责边界与禁止事项\n"
            "- 选择规则：什么情况下应该选择该动作\n"
            "要求：必须为以下所有动作生成描述，不得遗漏任何一个。\n"
            "每个动作的固定功能如下：\n"
            f"{action_list}"
        )
        payload.add_user_message(f"目标：{target}")
        logger.info("[%s][d=%s] 生成 action catalog", self.title, self.deepth)
        self.flow_send_request(payload)

    # action catalog 回包：确认收到的个数；不完整则重新生成
    def receive_action_catalog(self, data: dict) -> bool:
        if not isinstance(data, dict):
            data = {}
        for action in AEAction:
            desc = str(data.get(action.value, "") or "").strip()
            if desc:
                self._action_catalog[action.value] = desc
        received = len(self._action_catalog)
        expected = len(AEAction)
        if received < expected:
            logger.warning("[%s][d=%s] action catalog 不完整：收到 %d/%d，重新生成",
                           self.title, self.deepth, received, expected)
            self._init_action_catalog()
            return True
        logger.info("[%s][d=%s] action catalog 就绪（%d/%d）",
                    self.title, self.deepth, received, expected)
        self._orchestrate()
        return True
