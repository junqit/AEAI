"""AERoleGather - 背景确认能力 mixin。

以当前目标判断需要哪些前置信息，LLM 输出一个或多个二级任务（子目标），
串行派发子 flow 执行，全部完成后交回父 flow 推进。
"""
import logging

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from WorkFlows.FlowWork.AEFlowContext import ActionResult
from WorkFlows.FlowWork.AEFlowDelegate import AEFlowCompletEvent

logger = logging.getLogger(__name__)


class AERoleGatherFunction(AEFunctional):
    """背景确认回包功能性方法名。"""
    receiveGatherTasks = "receiveGatherTasks"


class AERoleGather(AERole):
    """背景确认能力 mixin：根据当前目标生成二级任务（子目标），串行派发子 flow 执行。"""

    # gather_context：根据当前目标的大小，请求 LLM 输出一个或多个需要完成的二级目标或任务
    def do_gather(self, action_result: ActionResult) -> None:
        out_schema = self.generateFlowOutput(AERoleGatherFunction.receiveGatherTasks, {
            "tasks": [llm_generate("需要完成的二级目标或任务")],
        })
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "请根据当前目标，判断需要哪些前置信息或子任务才能达成目标。"
            "输出一个或多个二级目标或任务，每个须是明确的单体任务、可由系统自行完成。"
        )
        self.flow_send_request(payload)

    # 接收二级任务列表，串行派发子 flow；空则直接完成
    def receiveGatherTasks(self, data: dict) -> bool:
        tasks = data.get("tasks") if isinstance(data, dict) else None
        if tasks is None and isinstance(data, str):
            tasks = [data] if data.strip() else []
        elif not isinstance(tasks, list):
            tasks = []
        logger.info("[%s][d=%s] 背景确认拆解出 %d 个二级任务", self.title, self.deepth, len(tasks))
        first_child = None
        for i, task in enumerate(tasks):
            goal = str(task or "").strip() if isinstance(task, str) else str(task.get("goal", "") or "").strip() if isinstance(task, dict) else ""
            if not goal:
                continue
            logger.info("  二级任务 %d：%s", i + 1, goal)
            child = self._create_subflow(goal)
            if first_child is None:
                first_child = child
        if first_child is None:
            self.flow_complete("")
            return True
        first_child.on_flow_start()
        logger.info("[%s][d=%s] 创建二级任务并启动首个（串行）", self.title, self.deepth)
        return True
