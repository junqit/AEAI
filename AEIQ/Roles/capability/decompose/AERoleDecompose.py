"""AERoleDecompose - 任务拆解 mixin。

do_decompose → requestTargetFromReason(receive_decompose_target) → 回包路由到 receive_decompose_target（写入 goal）→
request_decompose(handle_decompose) → 回包路由到 handle_decompose（处理列表：创建子 flow + orchestrate）。
本类继承 AEDecomposeCapability（请求构建），定义拆解编排与回包接收。
"""
import logging

from Roles.RoleBase.Capability.AEDecomposeCapability import AEDecomposeCapability
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class AERoleDecomposeFunction(AEFunctional):
    """任务拆解回包功能性方法名（调用方自己的接收方法）。"""
    receive_decompose_target = "receive_decompose_target"   # 根因生成目标回包接收
    handle_decompose = "handle_decompose"


class AERoleDecompose(AEDecomposeCapability, AERole):
    """任务拆解 mixin：据已优化问题与当前角色能力范围，拆成多个任务。
    本类继承 AEDecomposeCapability（请求构建），定义拆解编排与回包接收。"""

    # decompose 动作：从 input.get_target() 读取目标拆解，未给则请求 LLM 拆解
    def do_decompose(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(AERoleDecomposeFunction.receive_decompose_target)

    # 接收根因生成目标回包，写入 goal 后请求 LLM 拆解（经 funcationkey 路由到本方法）
    def receive_decompose_target(self, data) -> bool:
        if not self.apply_target_from_data(data):
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("目标生成失败")
            return True
        self.request_decompose(AERoleDecomposeFunction.handle_decompose)
        return True

    # 接收拆解回包列表，逐个创建子 flow 并启动，再 orchestrate（经 funcationkey 路由到本方法）
    def handle_decompose(self, data) -> bool:
        subflows = self.parse_tasks_to_subflows(data)
        if len(subflows) >= 2:
            for child in subflows:
                child.on_flow_start()
            logger.info("[%s][d=%s] 已启动 %d 个子任务（并行），等待完成后汇总", self.title, self.deepth, len(subflows))
            return True
        self.orchestrate()
        return True
