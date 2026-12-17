"""AERoleSerial - 串行任务拆解 mixin。

do_serial_decompose → requestTargetFromReason(receive_serial_target) → 回包路由到 receive_serial_target（写入 goal）→
request_serial(handle_serial) → 回包路由到 handle_serial（按序执行串行子任务，上游 output 喂下游）。
本类继承 AESerialCapability（请求构建），定义串行编排与回包接收。
"""
import logging

from Roles.RoleBase.Capability.AESerialCapability import AESerialCapability
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class AERoleSerialFunction(AEFunctional):
    """串行拆解回包功能性方法名（调用方自己的接收方法）。"""
    receive_serial_target = "receive_serial_target"
    handle_serial = "handle_serial"


class AERoleSerial(AESerialCapability, AERole):
    """串行任务拆解 mixin：将【当前任务】拆解为一组有序串行子任务，按序执行，上游 output 喂下游。
    本类继承 AESerialCapability（请求构建），定义串行编排与回包接收。"""

    # serial_decompose 行动：从 input.get_target() 读取目标，未给则请求 LLM 生成
    def do_serial_decompose(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(AERoleSerialFunction.receive_serial_target)

    # 接收根因生成目标回包，写入 goal 后请求 LLM 串行拆解（经 funcationkey 路由到本方法）
    def receive_serial_target(self, data) -> bool:
        if not self.apply_target_from_data(data):
            logger.warning("[%s][d=%s] 串行目标生成失败", self.title, self.deepth)
            self.flow_complete("目标生成失败")
            return True
        self.request_serial(AERoleSerialFunction.handle_serial)
        return True

    # 接收串行拆解回包：空列表→当前任务不可拆解（可独立完成），回到决策循环；有序列表→按序执行
    def handle_serial(self, data) -> bool:
        targets = self._parse_serial_tasks(data)
        if not targets:
            self.orchestrate()
            return True
        # 串行执行：按序创建 subflow，上游 output 喂下游，同步执行
        results = []
        prev_output = ""
        for i, target in enumerate(targets):
            sub = self._create_subflow(target)
            if i > 0 and prev_output:
                sub.input.content = f"{target}\n\n上游结果：\n{prev_output}"
            sub.on_flow_start()
            prev_output = sub.output.outResult or ""
            results.append(prev_output)
        self.flow_complete("\n".join(r for r in results if r))
        return True

    @staticmethod
    def _parse_serial_tasks(data) -> list:
        if isinstance(data, dict):
            tasks = data.get("items") or data.get("tasks") or []
        elif isinstance(data, list):
            tasks = data
        else:
            tasks = []
        if not isinstance(tasks, list):
            tasks = []
        targets = []
        for t in tasks:
            target = t.get("target") if isinstance(t, dict) else t
            target = str(target or "").strip()
            if target:
                targets.append(target)
        return targets
