"""
AEOrchestrator - LLM 驱动的自主决策编排器。

替代 AERoleExcutor 的硬编码执行链：LLM 理解问题全貌后，自主判断需要什么能力
来全面解决问题，按需调用对应能力（角色信息/目标优化/背景确认/任务拆解/作答/脚本），
结果回写 flow 自身状态 + AEFlowContext（只存 background/action_history/errors），继续决策直到完成。

现有能力 mixin（AERoleClarify/AERoleOptimize/AERoleGather/
AERoleDecompose/AERoleAnswer/AERoleExecute）作为 action handler 被调用，
不再是固定序列中的步骤。
"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT
from WorkFlows.FlowWork.AEFlowDelegate import AEFlowCompletEvent
from WorkFlows.FlowWork.AEFlowInput import AEFlowInput
from WorkFlows.FlowWork.AEFlowOutput import AEFlowOutput
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE, AEAction
from Roles.capability.AERoleClarify import AERoleClarify
from Roles.capability.AERoleOptimize import AERoleOptimize
from Roles.capability.AERoleGather import AERoleGather
from Roles.capability.AERoleVerify import AERoleVerify
from Roles.capability.AERoleSynthesize import AERoleSynthesize
from Roles.capability.AERoleComplete import AERoleComplete
from Roles.RoleBase.AERoleBase import AERoleBase
from Roles.capability.AERoleDecompose import AERoleDecompose
from Roles.capability.AERoleAnswer import AERoleAnswer
from Roles.capability.AERoleExecute import AERoleExecute

logger = logging.getLogger(__name__)


class AEOrchestratorFunction(AEFunctional):
    """Orchestrator 回包功能性方法名。"""
    receive_orchestrate = "receive_orchestrate"
    receive_action_catalog = "receive_action_catalog"


class AEOrchestrator(AERoleClarify, AERoleOptimize, AERoleGather, AERoleExecute,
                     AERoleDecompose, AERoleVerify, AERoleSynthesize, AERoleComplete, AERoleAnswer,
                     AERoleBase):
    """LLM 驱动的自主决策编排器：LLM 理解问题 → 自主选能力 → 执行 → 结果回写 → 继续决策。

    替代 AERoleExcutor 的硬编码链路（on_flow_start→requestRoleInformation→...→flow_complete），
    改为 LLM 看上下文全貌自主决定下一步。现有能力 mixin 作为 action handler 按需调用。
    flow 自身状态（title/responsibility/input.goal 等）直接读取，不经 AEFlowContext 中转。
    """

    # 已发起的决策轮数（每个 action 后 LLM 决定下一步的计数；温度递增与防循环用）
    decision_round: int = 0

    def on_flow_start(self, flowInput=None) -> bool:
        if not super().on_flow_start(flowInput):
            logger.warning("[%s][d=%s] on_flow_start 失败：基类未启动", self.title, self.deepth)
            self.flow_complete(
                {AE_IDENT: self.delegate.ident if self.delegate is not None else self.ident,
                 AE_CONTENT: "flow 启动失败"},
                AEFlowCompletEvent.error,
            )
            return False
        self._init_action_catalog()
        return True

    # ==================== action catalog 初始化（LLM 生成） ====================

    # action 固定功能描述（做什么，不针对问题）
    ACTION_DESCRIPTIONS = {
        AEAction.clarify_role: "根据当前问题及目标，界定完成任务所需的角色身份（title）、职责范围（responsibility）与角色指令（rolePrompt）。明确角色需要具备的专业能力、承担的具体职责、执行原则及能力边界。可以定义角色身份、专业要求和行为规范，但不得虚构真实资质、工具权限或专业能力，不负责优化目标、收集信息或执行实际任务。输出能够直接指导后续任务执行的角色定义。",
        AEAction.optimize_goal: "将用户的原始问题或模糊诉求转化为清晰、具体、可执行、可验证的目标。识别用户的核心意图、预期结果、歧义、缺失条件及约束，明确任务范围、预期交付物、成功标准（successCriteria）和必要假设。可以优化目标表达、补充验收条件、识别目标冲突及不可行之处，但不得擅自改变用户原始意图、将未经确认的假设视为事实，或代替用户作出必要的决策。输出能够指导后续执行的明确目标及其验收标准。",
        AEAction.gather_context: "识别实现当前目标所必需、但现有上下文尚未明确提供的外部事实、数据、文档、证据及其他信息。区分已有信息、已验证事实、推断、假设与未知信息，分析信息缺口及其对目标完成的影响，并将必要的信息需求转化为可独立执行的信息获取任务，明确获取内容、推荐来源、获取方式、时效要求和完成标准。具备相应工具时可以直接获取信息，但不得编造事实、来源或检索结果，不得将未经验证的信息当作事实，也不得收集与目标无关的信息。输出明确的信息缺口及可执行的信息获取任务。",
        AEAction.execute_script: "通过当前环境实际提供且已授权的 Python、Shell、Ruby 等脚本执行能力，完成具有明确程序化执行路径的任务。分析执行条件，选择适当的语言和执行方式，编写并运行必要脚本，处理数据、执行计算、转换文件或完成其他可程序化操作，收集真实的 stdout、stderr、退出状态及执行结果。可以在合理范围内分析和修复执行错误，但不得声称执行未实际运行的代码，不得伪造执行结果，不得擅自访问未授权资源、执行破坏性操作或扩大执行权限。必须明确区分成功执行、部分执行、执行失败和未执行，输出真实、可追溯的执行记录及结果。",
        AEAction.decompose: "将当前目标拆解为多个职责明确、边界清晰、尽可能互不重叠，且合起来完整覆盖原始目标的最小可独立执行子任务。分析目标结构、必要工作内容、输入输出、执行依赖及验收条件，确定合理的任务粒度、执行顺序和并行关系。每个子任务必须具有独立、明确的目标、必要输入、预期输出和完成标准。可以识别任务所需的角色、信息及工具，但不得在拆解阶段将计划描述为实际执行结果，不得产生职责重复、无意义细分或遗漏关键工作的子任务。输出完整的子任务集合、任务依赖关系及执行建议。",
        AEAction.verify: "根据原始目标、子任务定义、验收标准及实际执行结果，对任务结果进行客观、独立的验证。检查各子任务结果是否真实存在、符合预期、具有充分证据，检查数据准确性、逻辑一致性、结果完整性及对原始目标的覆盖程度，识别缺失项、错误项、矛盾项和无法验证的内容。必须基于明确的验收标准和实际证据作出判断，输出 PASS 或 FAIL，并提供具体缺口、失败原因、证据及修复建议。所有必要验收条件均满足且关键结论有充分证据时判定 PASS；任何必要条件未满足、关键结果缺失或无法验证时判定 FAIL。不得伪造验证证据、降低验收标准、擅自修改原始目标或将未经验证的结果判定为 PASS。",
        AEAction.synthesize: "将已完成的子任务结果、有效背景信息、相关事实及证据进行系统整合，形成逻辑连贯、内容完整、能够直接回应原始目标的候选答案。识别不同结果之间的关联、依赖、重复和冲突，对重复信息进行合并，对互补信息进行整合，对存在冲突的信息保留必要说明，并确保重要结论能够追溯到相应证据。可以基于已有证据进行综合分析和合理推理，但不得编造缺失事实、虚构执行结果、掩盖反面证据或将未经证实的推测表述为确定结论。输出完整候选答案、支撑证据、信息缺口、未解决冲突及必要的不确定性说明，不负责替代子任务执行或最终验收。",
        AEAction.complete: "基于当前任务已有的执行结果、验证状态及候选答案，完成最终结论的整理与交付。优先使用已经明确且经过验证的显式结论；不存在显式结论时，根据原始目标及已有可靠结果形成直接回应。确保最终输出满足用户的核心诉求、预期交付物及格式要求，并如实标明任务完成状态、验证状态、未解决问题及必要限制。可以对已有结果进行必要的整理、压缩和表达优化，但不得编造结论、伪造验证状态、掩盖失败项或引入缺乏依据的新事实。不得将部分完成或无法验证的任务包装为完全成功。输出明确、完整、真实的最终交付结果。",
        AEAction.answer: "针对无需复杂任务拆解、外部信息收集、多步骤执行或结果综合的简单明确问题，直接基于现有上下文、可靠知识和必要推理给出答案。准确识别用户意图，优先回答核心问题，并根据需要提供简要解释、计算过程、推理依据或必要示例。对于存在歧义但可以合理解释的问题，明确必要假设；对于缺少关键条件、依赖实时信息或超出现有知识与能力范围的问题，应明确说明限制或请求必要信息。可以直接完成简单事实问答、概念解释、基础计算、文本分析和一般逻辑推理，但不得编造事实、将猜测描述为确定结论，也不得将需要多步骤执行的复杂任务强行作为简单问题处理。无需进入任务拆解与结果汇总流程，直接输出准确、完整且与问题规模相匹配的答案。",
    }

    def _init_action_catalog(self) -> None:
        """LLM 根据当前目标 + action 固定功能，生成每个 action 的规则与范围（针对目标）。"""
        target = self.input.get_target() if self.input is not None else ""
        action_list = "\n".join(f"- {a.value}：{self.ACTION_DESCRIPTIONS[a]}" for a in AEAction)
        messages = [
            {
                AE_ROLE: AEConentRole.SYSTEM.value,
                AE_CONTENT: (
                    "根据下方目标，为每个动作生成针对性的规则与范围描述，包含：\n"
                    "- 可以做什么：该动作在当前目标下能执行的具体操作\n"
                    "- 不可以做什么：该动作的职责边界与禁止事项\n"
                    "- 选择规则：什么情况下应该选择该动作\n"
                    "要求：必须为以下所有动作生成描述，不得遗漏任何一个。\n"
                    "每个动作的固定功能如下：\n"
                    f"{action_list}"
                ),
            },
            {
                AE_ROLE: AEConentRole.USER.value,
                AE_CONTENT: f"目标：{target}",
            },
        ]
        flow_out = self.generateFlowOutput(AEOrchestratorFunction.receive_action_catalog)
        catalog = {a.value: llm_generate(f"{a.value} 针对当前目标的规则与范围") for a in AEAction}
        flow_out.set_llm_out(catalog)
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=0.3)
        logger.info("[%s][d=%s] 生成 action catalog", self.title, self.deepth)
        self.flow_send_llm_request(payload)

    def receive_action_catalog(self, data: dict) -> bool:
        """LLM 回包：初始化 action catalog，确认收到的个数；不完整则重新生成。"""
        if not isinstance(data, dict):
            data = {}
        for action in AEAction:
            desc = str(data.get(action.value, "") or "").strip()
            if desc:
                self.flow_context.set_action(action.value, desc)
        received = self.flow_context.get_action_count()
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

    # ==================== 决策循环 ====================

    def _orchestrate(self) -> None:
        """请求 LLM 决策：看上下文全貌 + 可用动作，选择下一步。"""
        # 决策温度递增：首次 0.3，每次 +0.2，上限 0.9
        decision_temp = min(0.3 + self.decision_round * 0.2, 0.9)

        messages = self._build_decision_messages()
        flow_out = self.generateFlowOutput(AEOrchestratorFunction.receive_orchestrate)
        available_action_names = " / ".join(a.value for a in AEAction if a != self.born_action)
        flow_out.set_llm_out({
            "action": llm_generate(f"动作名：{available_action_names}"),
            "target": llm_generate("选择该动作的原因转变成需要完成的目标"),
            "reason": llm_generate("选择该动作的原因"),
        })
        payload = AELLMPayload(messages=messages, out_schema=flow_out.out_schema, temperature=decision_temp)
        logger.info("[%s][d=%s] 编排决策第 %d 轮（temperature=%.1f）",
                    self.title, self.deepth, self.decision_round + 1, decision_temp)
        self.decision_round += 1
        self.flow_send_llm_request(payload)

    def _try_action(self, handler) -> None:
        """执行 action handler；不能处理（返回 False）则 _orchestrate 重新决策。"""
        if not handler():
            self._orchestrate()

    def receive_orchestrate(self, data: dict) -> bool:
        """LLM 决策回包：执行选定的动作。"""
        self.decision_round = 0  # 每次收到重置，下轮决策从 0 开始
        if not isinstance(data, dict):
            data = {}
        action_str = data.get("action", "")
        target = str(data.get("target", "") or "").strip()
        reason = str(data.get("reason", "") or "").strip()

        logger.info("[%s][d=%s] LLM 决策: action=%s, target=%s, reason=%s",
                    self.title, self.deepth, action_str, target[:80], reason[:80])

        # 按动作分发；无效 action 直接 error 终止，不重试（防循环）
        try:
            action = AEAction(action_str)
        except ValueError:
            logger.warning("[%s][d=%s] 未识别的动作 %s，error 终止", self.title, self.deepth, action_str)
            self.flow_complete(
                {AE_IDENT: self.delegate.ident if self.delegate is not None else self.ident,
                 AE_CONTENT: f"未识别的动作：{action_str}"},
                AEFlowCompletEvent.error,
            )
            return True

        # 更新 born_action 为当前 action，下次决策不可重复此步骤；记录已执行 action（供 _action_catalog 过滤，推动收敛）
        self.born_action = action
        self.flow_context.record_action_result(action.value, self.input.get_target() if self.input is not None else "")

        if action == AEAction.clarify_role:
            self.requestRoleInformation()
        elif action == AEAction.optimize_goal:
            self.requestOptimizeInput()
        elif action == AEAction.gather_context:
            self.requestContextNeeded()
        elif action == AEAction.decompose:
            self.do_decompose()
        elif action == AEAction.execute_script:
            self.do_execute()
        elif action == AEAction.synthesize:
            self._try_action(self.do_synthesize)
        elif action == AEAction.verify:
            self._try_action(self.do_verify)
        elif action == AEAction.answer:
            self.requestLLMAnswer()
        elif action == AEAction.complete:
            self.requestComplete()
        else:
            self._orchestrate()
        return True

    # ==================== 决策消息构建（直接从 flow 自身读，不经 AEFlowContext 中转） ====================

    def _build_decision_messages(self) -> list:
        """构建 LLM 决策消息：角色身份 + 可用动作 + 当前上下文 + 指令。"""
        messages = []

        # SYSTEM: 角色身份（直接从 self.title/self.responsibility 读）
        system_parts = []
        if self.title:
            system_parts.append(f"身份：{self.title}")
        if self.responsibility:
            system_parts.append(f"能力范围：{self.responsibility}")
        if system_parts:
            messages.append({AE_ROLE: AEConentRole.SYSTEM.value, AE_CONTENT: "".join(system_parts)})

        # SYSTEM: 可用动作清单（动态过滤已有信息的能力）
        messages.append({
            AE_ROLE: AEConentRole.SYSTEM.value,
            AE_CONTENT: self._action_catalog(),
        })

        # USER: 当前目标
        target = self.input.get_target() if self.input is not None else ""
        messages.append({
            AE_ROLE: AEConentRole.USER.value,
            AE_CONTENT: (
                f"当前目标：{target}\n\n"
                "依据当前上下文，选择下一步动作。"
            ),
        })
        return messages

    def _action_catalog(self) -> str:
        """动作清单（action catalog 由 LLM 在 on_flow_start 时生成，存 flow_context）。
        过滤已执行动作（_action_results）与 born_action，推动 flow 收敛、避免重复执行同一动作。"""
        born_action = self.born_action
        done_actions = self.flow_context.get_done_actions()
        lines = ["可用动作："]
        if born_action:
            lines.append(f"（本 flow 由 {born_action.value} 创建，不可再选 {born_action.value}，避免同动作递归）")
        for action in AEAction:
            if action == born_action:
                continue
            if action.value in done_actions:
                continue  # 已执行且记录结果的动作不再可选，推动收敛
            desc = self.flow_context.get_action_description(action.value)
            lines.append(f"- {action.value}：{desc}")
        return "\n".join(lines)

    # ==================== LLM 请求：加父 flow 步骤结论作为背景，确保上下文完整 ====================

    def flow_send_llm_request(self, payload: "AELLMPayload") -> None:
        """发送 LLM 请求前加自己的步骤结论作为背景；super 层层调用，每层加各自的 context。"""
        context = self.flow_context.to_prompt()
        if context:
            payload.messages.insert(0, {
                AE_ROLE: AEConentRole.SYSTEM.value,
                AE_CONTENT: f"步骤结论：\n{context}",
            })
        super().flow_send_llm_request(payload)

    # ==================== 子 flow 创建（gather_context / decompose 统一调用） ====================

    def _create_subflow(self, target: str):
        """创建子 flow 处理独立目标（已 add_flow，未 on_flow_start，由调用方决定启动）。"""
        from Roles.AEOrchestrator import AEOrchestrator
        sub = AEOrchestrator(
            flowOutput=AEFlowOutput(ident=self.ident, out_schema={AE_CONTENT: llm_generate("子任务结论")}),
        )
        sub.update_flow_input(AEFlowInput(content=target, ident=sub.ident, role=self.role.role if self.role is not None else None))
        sub.born_action = self.born_action
        self.add_flow(sub)
        return sub

    # ==================== 子 flow 完成：记录子 flow 目标与结果 ====================

    def receive_flow_complete(self, flowOutput) -> bool:
        """子 flow 完成回调：通过 flowOutput.ident 直接获取对应子 flow，记录 subflow_result；其余交 super。"""
        ident = flowOutput.ident if flowOutput is not None else ""
        sub = self._flows.get(ident) if ident else None
        if sub is not None:
            self.flow_context.record_subflow_result(sub)
        return super().receive_flow_complete(flowOutput)

    # 全完成时回 _orchestrate 走收敛链（替代基类 summarize_to_llm 直接 flow_complete）
    def summarize_to_llm(self) -> None:
        self._orchestrate()

    # ==================== 能力回包 → 判断 super 返回值，正确推进 / 失败 error 终止 ====================

    def receiveContextNeeded(self, data: dict) -> bool:
        """背景确认回包：super 派发子 flow；无 target 返回 False → _orchestrate 重新决策。"""
        result = super().receiveContextNeeded(data)
        if not result:
            self._orchestrate()
        return True

    def receiveRoleInfomation(self, data: dict) -> bool:
        """角色信息回包：super 写入 title/responsibility；_orchestrate 继续决策。"""
        result = super().receiveRoleInfomation(data)
        if not result:
            logger.warning("[%s][d=%s] 角色信息生成失败，_orchestrate 重新决策", self.title, self.deepth)
        self._orchestrate()
        return True

    def receiveOptimizeInput(self, data: dict) -> bool:
        """目标优化回包：super 写入 input.goal；_orchestrate 继续决策。"""
        result = super().receiveOptimizeInput(data)
        if not result:
            logger.warning("[%s][d=%s] 目标优化失败，_orchestrate 重新决策", self.title, self.deepth)
        self._orchestrate()
        return True

    def receive_synthesize(self, data: dict) -> bool:
        """综合汇总回包：super 写入 synthesis；_orchestrate 继续决策。"""
        result = super().receive_synthesize(data)
        if not result:
            logger.warning("[%s][d=%s] 综合汇总为空，_orchestrate 重新决策", self.title, self.deepth)
        self._orchestrate()
        return True

    def receive_verify(self, data: dict) -> bool:
        """验证回包：super 判定 passed；_orchestrate 继续决策。"""
        result = super().receive_verify(data)
        if not result:
            logger.warning("[%s][d=%s] 验证未通过，_orchestrate 重新决策", self.title, self.deepth)
        self._orchestrate()
        return True
