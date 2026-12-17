"""AERoleVerify - 验证能力 mixin（收敛链 verify 阶段，汇总前闸门）。

子任务完成后、汇总前，验证子任务结果是否齐备/有效/覆盖原目标，结论写入 flow_context（中间流程结论）。
生成总目标后先确认是否可拆解为多个子目标——可拆解则派子 flow，不可拆解（原子）则请求 LLM 验证。
作为 mixin 混入 AERole，回包 receive_verify 落在宿主实例上。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.Capability.AEDecomposeCapability import AEDecomposeCapability
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AERoleVerifyFunction(AEFunctional):
    """验证回包功能性方法名。"""
    receive_verify_target = "receive_verify_target"   # 根因生成目标回包接收
    handle_verify_decompose = "handle_verify_decompose"   # 拆解确认回包（可拆解→子 flow；不可拆解→验证）
    receive_verify = "receive_verify"


class AERoleVerify(AEDecomposeCapability, AERole):
    """验证能力 mixin：生成总目标后确认是否可拆解——可拆解则派子 flow，不可拆解则请求 LLM 验证。"""

    # verify 动作：根据【当前任务】请求 LLM 验证结果是否达成，产出 PASS/FAIL + 原因
    def do_verify(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(AERoleVerifyFunction.receive_verify_target)

    # 接收根因生成目标回包，写入 goal 后请求确认是否可拆解为多个子目标（经 funcationkey 路由到本方法）
    def receive_verify_target(self, data) -> bool:
        if not self.apply_target_from_data(data):
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("目标生成失败")
            return True
        self.request_decompose(AERoleVerifyFunction.handle_verify_decompose)
        return True

    # 接收拆解回包：0→complete；1→更新 goal + orchestrate；2+→start_subflows
    def handle_verify_decompose(self, data) -> bool:
        targets = self.parse_tasks(data)
        if not targets:
            self.flow_complete("无可执行任务")
            return True
        if len(targets) == 1:
            self.input.set_goal(targets[0])
            self.orchestrate()
            return True
        self.start_subflows(self.targets_to_subflows(targets))
        return True

    # 接收验证结论，flow_complete 直接返回结果（PASS/FAIL + 原因）
    def receive_verify(self, data: dict) -> bool:
        passed_str = ""
        reason = ""
        if isinstance(data, dict):
            passed_str = str(data.get("passed", "") or "").strip().upper()
            reason = str(data.get("reason", "") or "").strip()
        self.flow_complete(f"{'PASS' if passed_str.startswith('PASS') else 'FAIL'}: {reason}")
        return True
