"""AEParallelCapability - 并行任务拆解能力 mixin（继承 AEFlowInfo）。

请求 LLM 将【当前任务】拆解为并行、互不关联的子任务列表；回包按调用方传入的 AEFunction（funcationkey）路由到调用方自己的接收方法。
由 AERole 继承使用；generateFlowOutput/deepth 经 AEFlowInfo 自持，flow_send_request 经 MRO 用 AEFlow。
"""
import logging
import uuid

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo

logger = logging.getLogger(__name__)


class AEParallelCapability(AEFlowInfo):
    """并行任务拆解能力 mixin（继承 AEFlowInfo）：请求拆解为并行子任务，回包路由到调用方自己的方法（经 AEFunction）。"""

    # 请求 LLM 拆解【当前任务】为任务列表；回包按 ae_function 路由到调用方自己的接收方法。
    # ae_function: 调用方接收方法的 AEFunctional（方法名），回包经 funcationkey 路由到 self.<ae_function>。
    def request_decompose(self, ae_function: AEFunctional) -> None:
        out_schema = self.generateFlowOutput(ae_function, {"items": [{
            "target": llm_generate("子任务的目标"),
            "reason": llm_generate("生成该目标的原因"),
        }]})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "判断【当前任务】是否可拆解为多个并行、互不关联的子任务。"
            "可拆解则返回各子任务；不可拆解则返回空列表（表明当前任务可独立完成）。\n"
            "items 数组：每个元素含 target（子任务目标）与 reason（生成该子任务的原因）。"
        )
        self.flow_send_request(payload)

    # 解析拆解回包，返回有效 target 列表（不创建子 flow，供调用方按数量决策）
    def parse_tasks(self, data) -> list:
        if isinstance(data, dict):
            tasks = data.get("items") or data.get("tasks") or []
        elif isinstance(data, list):
            tasks = data
        elif isinstance(data, str):
            tasks = [data] if data.strip() else []
        else:
            tasks = []
        if not isinstance(tasks, list):
            tasks = []
        logger.info("[%s][d=%s] 拆解出 %d 个任务", self.title, self.deepth, len(tasks))
        targets = []
        for i, t in enumerate(tasks):
            if isinstance(t, dict):
                target = t.get("target") or ""
                logger.info("  任务 %d：target=%s | reason=%s", i + 1, t.get("target"), t.get("reason"))
            else:
                target = t
                logger.info("  任务 %d：%s", i + 1, t)
            target = str(target or "").strip()
            if target:
                targets.append(target)
        return targets

    # 按 target 列表创建子 flow（共享 group_ident），供 2+ 任务并行派发
    def targets_to_subflows(self, targets) -> list:
        group_ident = uuid.uuid4().hex
        subflows = []
        for target in targets:
            sub = self._create_subflow(target)
            sub.group_ident = group_ident
            subflows.append(sub)
        return subflows
