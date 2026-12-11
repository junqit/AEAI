"""AERoleDecompose - 任务拆解 mixin。

提供 requestWorkflow / receiveWorkflow：据已优化的问题与当前角色能力范围，拆解成多个任务，
每项含任务目标（target）与生成原因（reason）；目标不可再拆解时返回空列表，receiveWorkflow 解析任务列表并打印。
"""
import logging

from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT, AE_IDENT
from WorkFlows.FlowWork.AEFlowDelegate import AEFlowCompletEvent
from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AERoleDecomposeFunction(AEFunctional):
    """任务拆解回包功能性方法名。"""
    receiveWorkflow = "receiveWorkflow"


class AERoleDecompose(AERole):
    """任务拆解 mixin：据已优化问题与当前角色能力范围，拆成多个任务。"""

    # 据当前目标拆解为并行、互不依赖的原子二级子任务。
    def requestWorkflow(self) -> None:
        out_schema = self.generateFlowOutput(AERoleDecomposeFunction.receiveWorkflow, {
            "tasks": [{
                "target": llm_generate("该原子性子任务的目标"),
                "reason": llm_generate("生成该目标的原因"),
            }]
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        if self.role is not None and self.role.workflow_rule:
            payload.add_system_message(self.role.workflow_rule)
        payload.add_user_message(
            "根据当前目标拆解为二级子任务，填入 tasks 字段，每项含 target 与 reason。"
            "要求：\n"
            "- 每个子任务须为原子性任务，可独立完成；\n"
            "- 所有子任务并行、互不依赖，不得拆出有依赖关系的任务（有依赖的合并为一个）；\n"
            "- 当目标涉及多个主体时，每个主体须拆为独立的子任务；\n"
            "- 若当前目标已是原子任务、不可再拆解，返回空任务列表。"
        )
        self.flow_send_request(payload)

    # 接收任务列表并并行派发子 flow；空（目标已是原子任务）直接 _orchestrate 进决策循环。
    def receiveWorkflow(self, data: dict) -> bool:
        tasks = data.get("tasks") if isinstance(data, dict) else None
        if tasks is None and isinstance(data, str):
            tasks = [data] if data.strip() else []
        elif not isinstance(tasks, list):
            tasks = []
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
        else:
            logger.info("[%s][d=%s] 目标已是原子任务，无拆解，进入决策循环", self.title, self.deepth)
            self._orchestrate()
        return True

    # decompose 动作：从 input.get_target() 读取目标拆解，未给则请求 LLM 拆解
    def do_decompose(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(self._decompose_with_target)

    # target 就绪后：失败 error 终止；成功直接请求 LLM 拆解二级子目标
    def _decompose_with_target(self, success: bool) -> None:
        if not success:
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("目标生成失败", AEFlowCompletEvent.error)
            return
        self.requestWorkflow()
