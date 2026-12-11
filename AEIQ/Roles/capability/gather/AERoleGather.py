"""AERoleGather - 背景确认能力 mixin。

以当前目标判断需要哪些前置信息，LLM 输出一个或多个二级任务（子目标），
并行派发子 flow 执行，全部完成后交回父 flow 推进。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEActionInfo import AEActionInfo
from WorkFlows.FlowWork.AEFlowDelegate import AEFlowCompletEvent

logger = logging.getLogger(__name__)


class AERoleGatherFunction(AEFunctional):
    """背景确认回包功能性方法名。"""
    receiveGatherTasks = "receiveGatherTasks"


class AERoleGather(AERole):
    """背景确认能力 mixin：根据当前目标生成二级任务（子目标），并行派发子 flow 执行。"""

    # gather_context：根据当前目标判断，原子任务不拆解、非原子才拆为多个二级子任务
    def do_gather(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(self._gather_with_target)

    # target 就绪后：成功则请求 LLM 输出二级任务，失败 error 终止
    def _gather_with_target(self, success: bool) -> None:
        if not success:
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("目标生成失败", AEFlowCompletEvent.error)
            return
        out_schema = self.generateFlowOutput(AERoleGatherFunction.receiveGatherTasks, {
            "tasks": [llm_generate("需要完成的二级目标或任务")],
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "根据当前目标判断是否需要拆解：若当前目标已足够明确且为可独立完成的原子任务，无需拆解，返回空任务列表；"
            "若当前目标非原子，则拆解为多个互不重叠、可独立完成的原子子任务（二级目标），"
            "每个由系统自行完成、不需用户干预，有依赖的合并为一个任务，不得拆出重复工作；"
            "当前目标内有多个主体时，须按主体生成独立的任务目标。"
        )
        self.flow_send_request(payload)

    # 接收二级任务列表，并行派发子 flow；空二级任务（目标已明确）直接 _orchestrate 进决策循环。
    def receiveGatherTasks(self, data: dict) -> bool:
        tasks = data.get("tasks") if isinstance(data, dict) else None
        if tasks is None and isinstance(data, str):
            tasks = [data] if data.strip() else []
        elif not isinstance(tasks, list):
            tasks = []
        logger.info("[%s][d=%s] 背景确认拆解出 %d 个二级任务", self.title, self.deepth, len(tasks))
        started = 0
        for i, task in enumerate(tasks):
            goal = str(task or "").strip() if isinstance(task, str) else str(task.get("goal", "") or "").strip() if isinstance(task, dict) else ""
            if not goal:
                continue
            logger.info("  二级任务 %d：%s", i + 1, goal)
            child = self._create_subflow(goal)
            child.on_flow_start()
            started += 1
        if started > 0:
            logger.info("[%s][d=%s] 已启动 %d 个二级任务（并行）", self.title, self.deepth, started)
        else:
            logger.info("[%s][d=%s] 目标已明确，无需背景确认，进入决策循环", self.title, self.deepth)
            self._orchestrate()
        return True
