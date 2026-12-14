"""AERoleVerify - 验证能力 mixin（收敛链 verify 阶段，汇总前闸门）。

子任务完成后、汇总前，验证子任务结果是否齐备/有效/覆盖原目标，结论写入 flow_context（中间流程结论）。
作为 mixin 混入 AERole，回包 receive_verify 落在宿主实例上。
未通过由 Orchestrator 覆写 receive_verify 记 error 驱动补缺口；通过后由 complete 汇总。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AERoleVerifyFunction(AEFunctional):
    """验证回包功能性方法名。"""
    receive_verify_target = "receive_verify_target"   # 根因生成目标回包接收
    receive_verify = "receive_verify"


class AERoleVerify(AERole):
    """验证能力 mixin：子任务完成后验证其齐备/有效/覆盖原目标，产出 PASS/FAIL + 缺口（中间结论，写入 flow_context）。"""

    # verify 动作：根据当前目标请求 LLM 验证结果是否达成，产出 PASS/FAIL + 原因
    def do_verify(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(AERoleVerifyFunction.receive_verify_target)

    # 接收根因生成目标回包，写入 goal 后请求 LLM 验证（经 funcationkey 路由到本方法）
    def receive_verify_target(self, data) -> bool:
        if not self._apply_target_from_data(data):
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("目标生成失败")
            return True
        out_schema = self.generateFlowOutput(AERoleVerifyFunction.receive_verify, {
            "passed": llm_generate("验证是否通过：PASS 或 FAIL"),
            "reason": llm_generate("验证结论的原因：通过或不通过的理由"),
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.2)
        payload.add_user_message("请根据当前目标，验证已有结果是否完整达成目标，输出 PASS/FAIL 与原因。")
        self.flow_send_request(payload)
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
