"""AERoleDecompose - 任务拆解 mixin。

do_decompose → requestTargetFromReason → _decompose_with_target → request_decompose(callback)；
回包经 DecomposeCapability.receive_decompose 调 callback（_handle_decompose_tasks）处理列表：
逐个创建子 flow 并启动，再 _orchestrate 统一推进。
请求构建与回包派发由 DecomposeCapability 承担（AERole 继承），本类仅定义拆解编排与列表处理回调。
"""
import logging

from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AERoleDecompose(AERole):
    """任务拆解 mixin：据已优化问题与当前角色能力范围，拆成多个任务。
    请求构建与回包派发由 DecomposeCapability（AERole 继承）承担，本类仅定义拆解编排与列表处理回调。"""

    # decompose 动作：从 input.get_target() 读取目标拆解，未给则请求 LLM 拆解
    def do_decompose(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(self._decompose_with_target)

    # target 就绪后：失败 error 终止；成功请求 LLM 拆解（回包交 _handle_decompose_tasks 处理）
    def _decompose_with_target(self, success: bool) -> None:
        if not success:
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("目标生成失败")
            return
        self.request_decompose(self._handle_decompose_tasks)

    # 处理拆解出的任务列表：逐个创建子 flow 并启动，再 _orchestrate（作为 request_decompose 的回调）
    def _handle_decompose_tasks(self, tasks: list) -> None:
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
