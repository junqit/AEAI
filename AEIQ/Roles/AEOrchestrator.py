"""
AEOrchestrator - LLM 驱动的自主决策编排器。

替代 AERoleExcutor 的硬编码执行链：LLM 理解问题全貌后，自主判断需要什么能力
来全面解决问题，按需调用对应能力（角色信息/目标优化/背景确认/任务拆解/作答/脚本），
结果回写 flow 自身状态 + AEFlowContext（只存 background/action_history/errors），继续决策直到完成。

现有能力 mixin（AEActionClarify/AEActionOptimize/AERoleGather/
AERoleDecompose/AEActionAnswer/AERoleExecute）作为 action handler 被调用，
不再是固定序列中的步骤。
"""
import logging
from typing import Dict, Optional

from WorkFlows.FlowWork.AEFlowInfo import AE_IDENT, AE_CONTENT
from WorkFlows.FlowWork.AEFlowInput import AEFlowInput
from WorkFlows.FlowWork.AEFlowOutput import AEFlowOutput, AE_OUT_DATA
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AEAction.AEActionType import AEAction
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo
from Roles.capability.gather.AERoleGather import AERoleGather
# from Roles.capability.verify.AERoleVerify import AERoleVerify  # verify 暂禁用
from Roles.RoleBase.AERole import AERole
from Roles.capability.decompose.AERoleDecompose import AERoleDecompose
from Roles.capability.execute.AERoleExecute import AERoleExecute

logger = logging.getLogger(__name__)


class AEOrchestratorFunction(AEFunctional):
    """Orchestrator 回包功能性方法名。"""
    receive_catalog_then_orchestrate = "receive_catalog_then_orchestrate"   # catalog 就绪后进入决策循环
    receive_catalog_then_decision = "receive_catalog_then_decision"       # catalog 就绪后发决策请求
    receive_orchestrate = "receive_orchestrate"


class AEOrchestrator(AERoleGather, AERoleExecute,
                     AERoleDecompose, AERole):
    """LLM 驱动的自主决策编排器：LLM 理解问题 → 自主选能力 → 执行 → 结果回写 → 继续决策。

    替代 AERoleExcutor 的硬编码链路（on_flow_start→do_clarify→...→flow_complete），
    改为 LLM 看上下文全貌自主决定下一步。现有能力 mixin 作为 action handler 按需调用。
    flow 自身状态（title/responsibility/input.goal 等）直接读取，不经 AEFlowContext 中转。
    """

    def on_flow_start(self, flowInput: Optional[AEFlowInput] = None) -> bool:
        if not super().on_flow_start(flowInput):
            logger.warning("[%s][d=%s] on_flow_start 失败：flow 已启动", self.title, self.deepth)
            self.flow_complete("flow 已启动，重复启动失败")
            return False
        if self.born_action is not None and self.born_action.has_action:
            self._execute_born_action(self.born_action)
        else:
            self.request_action_catalog(AEOrchestratorFunction.receive_catalog_then_orchestrate)
        return True

    # 接收 action catalog 回包（或已就绪通知 data=None），写入后进入 orchestrate 决策（经 funcationkey 路由到本方法）
    def receive_catalog_then_orchestrate(self, data) -> bool:
        if data is not None:
            self._apply_catalog_data(data)
        logger.info("[%s][d=%s] action catalog 就绪，进入决策循环", self.title, self.deepth)
        self.orchestrate()
        return True

    # catalog 就绪后，有 born_action 则执行该 action，无则 orchestrate 决策
    def _execute_born_action(self, action_info: AEActionInfo) -> None:
        action = action_info.action
        logger.info("[%s][d=%s] subFlow 直接执行 action: %s", self.title, self.deepth, action.value)
        if action == AEAction.clarify_role:
            self.do_clarify(action_info)
        elif action == AEAction.optimize_goal:
            self.do_optimize(action_info)
        elif action == AEAction.gather_context:
            self.do_gather(action_info)
        elif action == AEAction.execute_script:
            self.do_execute(action_info)
        elif action == AEAction.decompose:
            self.do_decompose(action_info)
        # elif action == AEAction.verify:
        #     self.do_verify(action_info)
        elif action == AEAction.complete:
            self.do_complete()
        elif action == AEAction.answer:
            self.do_answer()
        else:
            self.orchestrate()

    # ==================== 决策循环 ====================

    # 进入决策循环：确保 action catalog 就绪后发决策请求。
    def orchestrate(self) -> None:
        self.request_action_catalog(AEOrchestratorFunction.receive_catalog_then_decision)

    # 接收 action catalog 回包（或已就绪通知 data=None），写入后发 LLM 决策请求（经 funcationkey 路由到本方法）
    def receive_catalog_then_decision(self, data) -> bool:
        if data is not None:
            self._apply_catalog_data(data)
        out_schema = self.generateFlowOutput(AEOrchestratorFunction.receive_orchestrate, {
            "action": llm_generate("选择的动作名"),
            "reason": llm_generate("选择该动作的原因，不含动作名"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        self._build_decision_messages(payload)
        self.flow_send_request(payload)
        return True

    def receive_orchestrate(self, data: dict) -> bool:
        """LLM 决策回包：执行选定的动作。"""
        result = AEActionInfo.from_data(data)

        logger.info("[%s][d=%s] LLM 决策: action=%s, reason=%s",
                    self.title, self.deepth, result.action, result.reason[:80])

        # 按动作分发；无效 action 直接 error 终止，不重试（防循环）
        if not result.has_action:
            raw = str(data.get("action", "") or "").strip() if isinstance(data, dict) else ""
            logger.warning("[%s][d=%s] 未识别的动作 %s，error 终止", self.title, self.deepth, raw)
            self.flow_complete(f"未识别的动作：{raw}")
            return True

        action = result.action
        if action in (AEAction.complete, AEAction.answer, AEAction.optimize_goal, AEAction.clarify_role):
            self._execute_born_action(result)
        else:
            # 派 subFlow 执行 action：target 由子 flow 在 on_flow_start 据 inputReason 生成，此处传空
            sub = self._create_subflow("")
            sub.born_action = result
            sub.on_flow_start()
        return True

    # ==================== 决策消息构建 ====================

    def _build_decision_messages(self, payload: "AELLMPayload") -> None:
        """构建 LLM 决策消息：catalog 适用性（system，只读）+ 可用动作与选择指令（user）。"""
        if self._action_catalog:
            catalog_lines = ["各动作在当前目标下的适用性（只读，作为选择依据）："]
            for k, v in self._action_catalog.items():
                catalog_lines.append(f"- {k}：{v}")
            payload.add_system_message("\n".join(catalog_lines))
        action_names = " / ".join(a.value for a in AEAction)
        payload.add_user_message(
            "根据当前目标与已有上下文，选择能够解决当前目标的下一步 Action。\n"
            f"可用动作（只能从以下选择，不得自创）：{action_names}"
        )

    # ==================== LLM 请求：统一加角色身份与上下文 ====================

    def flow_send_request(self, payload: "AELLMPayload", include_llm_history: bool = True) -> None:
        """发送 LLM 请求前加子 flow 结论、角色身份、本级目标；发起方加角色身份与子 flow 结论。"""
        if payload.deepth == self.deepth:
            logger.info("[FLOW] AEOrchestrator.flow_send_request: ident=%s deepth=%s is_originator=True",
                        self.ident, self.deepth)
        # 每层加本级目标：发起方作本次请求目标，中间转发层作上下文约束
        goal = self.input.get_target() if self.input is not None else ""
        if goal:
            if payload.deepth == self.deepth:
                payload.add_system_message(f"当前目标：{goal}")
            else:
                payload.add_system_message(f"上下文约束，不需要直接执行（第 {self.deepth} 级目标）：{goal}", 0)
        # 子 flow 结论与角色身份只在发起方添加（payload.deepth == self.deepth），中间转发层不加
        if payload.deepth == self.deepth:
            for result in self.flow_context.get_subflow_results():
                payload.add_system_message(result, 0)
            role_brief = self.role_brief()
            if role_brief:
                payload.add_system_message(role_brief, 0)
            user_content = payload.get_user_message()
            if user_content:
                self.flow_context.record_llm_request(user_content)
        # 用 ident 包装 out_schema 向上转发
        payload.out_schema = {
            AE_IDENT: self.ident,
            AE_OUT_DATA: payload.out_schema,
        }
        super().flow_send_request(payload)

    # 覆写 flow_receive_response：记录 LLM 回复到 flow_context 后交 super 路由，并返回 super 的路由结果
    def flow_receive_response(self, out_schema: "Optional[dict]") -> bool:
        inner = out_schema.get(AE_OUT_DATA) if isinstance(out_schema, dict) else None
        if inner is not None:
            self.flow_context.record_llm_response(str(inner))
        return super().flow_receive_response(out_schema)

    # ==================== 子 flow 创建（gather_context / decompose 统一调用） ====================

    def _create_subflow(self, target: str):
        """创建子 flow 处理独立目标（已 add_flow，未 on_flow_start，由调用方决定启动）。"""
        from Roles.AEOrchestrator import AEOrchestrator
        sub = AEOrchestrator(
            flowOutput=AEFlowOutput(ident=self.ident, out_schema={AE_CONTENT: llm_generate("任务结论")}),
        )
        sub.update_flow_input(AEFlowInput(content=target, ident=sub.ident))
        self.add_flow(sub)
        return sub

    # 全完成时回 orchestrate 走收敛链（替代基类 on_sub_flows_complete 直接 flow_complete）
    def on_sub_flows_complete(self) -> None:
        self.orchestrate()

    # ==================== 能力回包 → orchestrate 由 LLM 确认下一步 ====================

    def receiveRoleInfomation(self, data: dict) -> bool:
        """角色信息回包：super 写入 title/responsibility；orchestrate。"""
        result = super().receiveRoleInfomation(data)
        if not result:
            logger.warning("[%s][d=%s] 角色信息生成失败", self.title, self.deepth)
        self.orchestrate()
        return True

    def receiveOptimizeInput(self, data: dict) -> bool:
        """目标优化回包：super 写入 input.goal；orchestrate。"""
        result = super().receiveOptimizeInput(data)
        if not result:
            logger.warning("[%s][d=%s] 目标优化失败", self.title, self.deepth)
        self.orchestrate()
        return True
