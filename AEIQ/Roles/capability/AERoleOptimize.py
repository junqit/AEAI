"""
AERoleOptimize - 目标生成能力 mixin。

提供目标生成的两步 LLM 请求方法：
  requestOptimizeInput → receivePromptTemplate：以 role_brief 作系统提示，生成角色 prompt 模板；
  _requestGoalFormation → receiveOptimizeInput：综合工作名称/能力范围/prompt 模板，把问题做成
  可完成的目标（必须能准确、完整回答输出），存入 self.input.goal（不完成 flow）。
"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from WorkFlows.FlowWork.AEFlowContext import ActionResult

logger = logging.getLogger(__name__)


class AERoleOptimizeFunction(AEFunctional):
    """任务生成回包功能性方法名。"""
    receiveOptimizeInput = "receiveOptimizeInput"      # 接收生成的目标，存入 input.goal
    receivePromptTemplate = "receivePromptTemplate"    # 接收角色 prompt 模板并触发目标生成
    receiveTargetFromReason = "receiveTargetFromReason"  # 根据 inputReason 生成目标，存入 input.goal 后执行 born_action


class AERoleOptimize(AERole):
    """目标生成能力 mixin：目标生成相关 LLM 请求方法（requestOptimizeInput / receiveOptimizeInput）。
    goal（可完成的目标）由 input 持有（self.input.goal）。"""

    # 第一步：基于工作名称与工作能力生成通用角色 prompt（不含问题）
    def requestOptimizeInput(self, action_result: ActionResult) -> None:
        out_schema = self.generateFlowOutput(AERoleOptimizeFunction.receivePromptTemplate, {AE_CONTENT: llm_generate("角色 prompt 模板")})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "基于当前工作名称与工作能力，生成一个通用的角色 prompt 模板。\n"
            "该 prompt 模板将用于后续把问题做成可完成的目标，保证能准确、完整回答输出。\n"
            "要求：\n"
            "- 仅输出 prompt 模板本身，不含具体问题；\n"
            "- 模板应体现角色能力范围内的上下文、约束与处理方向；\n"
            "- 保持通用性，可适配各类问题。"
        )
        self.flow_send_request(payload)

    # 接收角色 prompt 模板，以其触发目标生成（不存 goal，故不推进执行器）
    def receivePromptTemplate(self, data: dict) -> bool:
        template = data.get(AE_CONTENT) if isinstance(data, dict) else None
        if template is None and isinstance(data, str):
            template = data
        self._requestGoalFormation(template or "")
        return True

    # 第二步：综合 工作名称/能力范围/prompt 模板 把问题做成可完成的目标（必须能准确、完整回答输出）
    def _requestGoalFormation(self, role_prompt: str) -> None:
        user_question = self.input.get_content() if self.input is not None else ""
        if not user_question:
            logger.warning("[%s][d=%s] 无问题，跳过目标生成", self.title, self.deepth)
            if self.input is not None:
                self.input.set_goal("")
            return
        out_schema = self.generateFlowOutput(AERoleOptimizeFunction.receiveOptimizeInput, {AE_CONTENT: llm_generate("可完成的目标")})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        user_parts = [
            "将【问题】转化为可完成的目标。",
            "要求：\n"
            "- 目标须准确、完整地回答问题，不得遗漏、不得偏离原意；\n"
            "- 依据角色身份、能力范围与角色指令形成目标，目标须可完成、可执行；\n"
            "- 仅输出目标本身，不回答问题、不解释。",
        ]
        if len(role_prompt) > 0:
            user_parts.append("【角色指令】\n" + role_prompt)
        user_parts.append("【问题】\n" + user_question)
        payload.add_user_message("\n\n".join(user_parts))
        self.flow_send_request(payload)

    # 接收生成的目标，存入 input.goal；goal 非空返回 True，否则 False
    def receiveOptimizeInput(self, data: dict) -> bool:
        goal = data.get(AE_CONTENT) if isinstance(data, dict) else None
        if goal is None and isinstance(data, str):
            goal = data
        if self.input is not None:
            self.input.set_goal(goal or "")
        return bool(self.input.get_goal() if self.input else "")

    # 根据决策原因（inputReason）生成对应目标，存入 input.goal 后继续执行 born_action。
    # 用于 born_action 子 flow 无 target（input.get_target() 为空）时兜底生成目标。
    def requestTargetFromReason(self) -> None:
        reason = self.input.get_target_reason() if self.input is not None else ""
        out_schema = self.generateFlowOutput(AERoleOptimizeFunction.receiveTargetFromReason, {AE_CONTENT: llm_generate("根据决策原因生成的单一明确可执行目标")})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "根据以下决策原因，生成本次动作要完成的具体、单一、可执行目标。\n"
            "要求：\n"
            "- 目标须可由系统自行完成（脚本/API/推理），不得是疑问或要求用户交互；\n"
            "- 目标须服务于决策原因所述方向，准确、明确、可验证；\n"
            "- 仅输出目标本身，不解释、不回答。\n\n"
            f"【决策原因】\n{reason}"
        )
        self.flow_send_request(payload)

    # 接收生成的目标，存入 input.goal；随后执行 born_action（host 为 AEOrchestrator，仅 born_action 路径触发）
    def receiveTargetFromReason(self, data: dict) -> bool:
        goal = data.get(AE_CONTENT) if isinstance(data, dict) else None
        if goal is None and isinstance(data, str):
            goal = data
        if self.input is not None:
            self.input.set_goal(goal or "")
        logger.info("[%s][d=%s] 根因生成目标: goal=%s", self.title, self.deepth, self.input.get_goal() if self.input else "")
        self._execute_born_action()
        return True
