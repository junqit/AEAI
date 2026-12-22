"""
AEFlow - Flow 基类。

方法分区：
  - set_delegate / add_flow / on_flow_start

本类只管工作流流转（路由 / 转发 / 完成判定 / 子 flow 编排）。
"""
import logging
import weakref
from typing import Optional, TYPE_CHECKING

from .AEFlowInfo import AEFlowInfo
from .AEFlowDelegate import AEFlowDelegateImpl
from .AEFlowInterface import AEFlowInterfaceImpl
from .AEFlowInput import AEFlowInput
from .AEFlowOutput import AEFlowOutput
from .AEFlowContext import AEFlowContext
from .AESubFlowManager import AESubFlowManager
from .AEFlowOutput import AEFlowCompleteResult
from Tools.Excutor.AERuntimeExcutor import AEFunctional


logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from .AEFlowDelegate import AEFlowDelegate


class AEFlow(AEFlowInfo, AEFlowDelegateImpl, AEFlowInterfaceImpl):
    """Flow 基类。"""

    def __init__(self, flowOutput: AEFlowOutput, ident: str = "", flowInput: Optional[AEFlowInput] = None):
        super().__init__(flowOutput=flowOutput, ident=ident, flowInput=flowInput)
        self.delegate: "Optional[AEFlowDelegate]" = None
        # 子 flow 管理器：保存子 flow，负责添加
        self.sub_flow_manager = AESubFlowManager()
        # 步骤结论上下文：记录子 flow 结果与 LLM 交互历史
        self.flow_context = AEFlowContext()

    # ==================== 接口实现 ====================

    # 子 flow 完成通知：success 记录结果到 flow_context，error 不记录；其余交 super 路由
    def receive_flow_complete(self, flowOutput) -> bool:
        sub_flow = self.sub_flow_manager.get_flow(flowOutput.source_ident)
        if sub_flow is not None and flowOutput.result == AEFlowCompleteResult.success:
            self.flow_context.record_subflow_result(sub_flow)
        return super().receive_flow_complete(flowOutput)

    # 注入 delegate（弱引用）
    def set_delegate(self, delegate: "AEFlowDelegate") -> None:
        self.delegate = weakref.proxy(delegate) if delegate is not None else None

    # ==================== 描述信息 hook（子类覆写提供更丰富描述）====================

    # flow 描述信息 hook，子类可覆写
    def flow_description(self) -> str:
        return f"[d={self.deepth}]"

    # 返回本 flow 完成信息（含子 flow 递归）
    def flow_complete_info(self) -> dict:
        info = {
            "ident": self.ident,
            "group_ident": self.group_ident,
            "title": self.title,
            "responsibility": self.responsibility,
            "question": "",
            "goal": self.input.get_goal() if self.input else "",
            "answer": "",
            "children": [sub.flow_complete_info() for sub in self.sub_flow_manager.all_flows()],
        }
        # question 取 flow 的输入（父 flow 传入的问题/子任务内容）
        if self.input is not None and isinstance(self.input, AEFlowInput):
            info["question"] = self.input.get_content() or ""
        # answer 取 flow 产出（output.outResult，由 receive_summarize_result 填充）
        if self.output is not None:
            info["answer"] = self.output.outResult or ""
        return info

    # ==================== 子 flow 启动 ====================

    # 启动子 flow：每个子 flow 起独立线程跑 on_flow_start（异步，不阻塞调用方）。
    # 线程内 try/except：异常时 flow_complete 确保闭环，避免父 flow 永等。
    def start_subflows(self, subflows) -> None:
        import threading
        def _run(child):
            try:
                child.on_flow_start()
            except Exception as e:
                logger.error("[%s][d=%s] 子 flow 线程异常: %s", child.title, child.deepth, e, exc_info=True)
                try:
                    child.flow_complete(f"子 flow 执行异常：{e}", AEFlowCompleteResult.error)
                except Exception:
                    pass
        for child in subflows:
            threading.Thread(target=_run, args=(child,), daemon=True).start()

    # ==================== Delegate 实现 ====================
