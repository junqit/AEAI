"""AEDecomposeCapability - 任务拆解能力 mixin（继承 AEFlowInfo）。

请求 LLM 将当前目标拆解为任务列表；回包按调用方传入的 AEFunction（funcationkey）路由到调用方自己的接收方法。
由 AERole 继承使用；generateFlowOutput/deepth 经 AEFlowInfo 自持，flow_send_request 经 MRO 用 AEFlow。
"""
import logging
import uuid

from Context.Context.AELLMPayload import AELLMPayload, llm_generate
from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo

logger = logging.getLogger(__name__)


class AEDecomposeCapability(AEFlowInfo):
    """任务拆解能力 mixin（继承 AEFlowInfo）：请求拆解，回包路由到调用方自己的方法（经 AEFunction）。"""

    # 请求 LLM 拆解当前目标为任务列表；回包按 ae_function 路由到调用方自己的接收方法。
    # ae_function: 调用方接收方法的 AEFunctional（方法名），回包经 funcationkey 路由到 self.<ae_function>。
    def request_decompose(self, ae_function: AEFunctional) -> None:
        out_schema = self.generateFlowOutput(ae_function, {"items": [{
            "target": llm_generate("该原子性子任务的目标"),
            "reason": llm_generate("生成该目标的原因"),
        }]})
        payload = AELLMPayload(out_schema=out_schema, deepth=self.deepth, temperature=0.3)
        payload.add_user_message(
            "根据当前目标判断是否可拆解：若已是单一原子任务、不可再拆解，返回空列表（items 为空）；"
            "否则拆解为 2 个及以上互不依赖、可并行完成的原子子任务，每项含 target 与 reason。"
            "目标内有多个主体时，为每个主体生成相应的独立子任务；存在依赖的任务合并为一个。"
        )
        self.flow_send_request(payload)

    # 解析拆解回包任务列表，为每个有效 target 创建子 flow（仅创建，不启动），返回子 flow（AEOrchestrator）列表。
    # 启动（on_flow_start）交由调用方子类决定。供 handle_X_decompose 调用，统一解析逻辑。
    def parse_tasks_to_subflows(self, data) -> list:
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
        group_ident = uuid.uuid4().hex  # 同一批子 flow 共享 group_ident
        subflows = []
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
            sub = self._create_subflow(target)
            sub.group_ident = group_ident
            subflows.append(sub)
        return subflows

    # 并行启动子 flow：每个子 flow 起独立线程跑 on_flow_start（显式并行，不依赖网络层 async）。
    def start_subflows(self, subflows) -> None:
        import threading
        for child in subflows:
            threading.Thread(target=child.on_flow_start, daemon=True).start()
