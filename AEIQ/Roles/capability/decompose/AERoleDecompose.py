"""AERoleDecompose - 任务拆解 mixin。

do_decompose → requestTargetFromReason(receive_decompose_target) → 回包路由到 receive_decompose_target（写入 goal）→
request_decompose(handle_decompose) → 回包路由到 handle_decompose（处理列表：创建子 flow + _orchestrate）。
请求构建由 DecomposeCapability 承担（AERole 继承），本类定义拆解编排与回包接收。
"""
import logging

from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo
from Tools.Excutor.AERuntimeExcutor import AEFunctional

logger = logging.getLogger(__name__)


class AERoleDecomposeFunction(AEFunctional):
    """任务拆解回包功能性方法名（调用方自己的接收方法）。"""
    receive_decompose_target = "receive_decompose_target"   # 根因生成目标回包接收
    handle_decompose = "handle_decompose"


class AERoleDecompose(AERole):
    """任务拆解 mixin：据已优化问题与当前角色能力范围，拆成多个任务。
    请求构建由 DecomposeCapability（AERole 继承）承担，本类定义拆解编排与回包接收。"""

    # decompose 动作：从 input.get_target() 读取目标拆解，未给则请求 LLM 拆解
    def do_decompose(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(AERoleDecomposeFunction.receive_decompose_target)

    # 接收根因生成目标回包，写入 goal 后请求 LLM 拆解（经 funcationkey 路由到本方法）
    def receive_decompose_target(self, data) -> bool:
        if not self._apply_target_from_data(data):
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("目标生成失败")
            return True
        self.request_decompose(AERoleDecomposeFunction.handle_decompose)
        return True

    # 接收拆解回包列表，逐个创建子 flow 并启动，再 _orchestrate（经 funcationkey 路由到本方法）
    def handle_decompose(self, data) -> bool:
        tasks = data if isinstance(data, list) else ([data] if isinstance(data, str) and data.strip() else [])
        logger.info("[%s][d=%s] 拆解出 %d 个任务：", self.title, self.deepth, len(tasks))
        started = 0
        for i, t in enumerate(tasks):
            if isinstance(t, dict):
                target = t.get("target") or ""
                logger.info("  任务 %d：target=%s | reason=%s", i + 1, t.get("target"), t.get("reason"))
            else:
                target = t
                logger.info("  任务 %d：%s", i + 1, t)
            target = str(target or "").strip()
            if not target:
                continue
            child = self._create_subflow(target)
            child.on_flow_start()
            started += 1
        if started > 0:
            logger.info("[%s][d=%s] 已启动 %d 个子任务（并行），等待完成后汇总", self.title, self.deepth, started)
        self._orchestrate()
        return True
