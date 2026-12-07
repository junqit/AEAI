"""
AEFlowDelegate - Flow 内部信息向外流转的委托协议 + AEFlowCompletEvent 事件 + AEFlowDelegateImpl 实现。

Flow 在执行过程中通过该 Delegate 与外部交互：
  1. flow_send_request                发送请求载荷
  2. on_flow_start              启动 flow（置 input、切 processing）
  3. add_flow      添加下一个待执行的子 flow

任何类只要实现以下方法即视为符合协议，无需继承。

AEFlowDelegateImpl 为协议方法的实例实现（mixin）。方法内部以 self 引用所属 flow。

本类管工作流流转（结果路由 / 子 flow 编排 / 完成聚合触发）；所有子 flow 完成时调 on_sub_flows_complete
整理子结果完成本 flow（仅 flow 控制）。
"""
import logging
from enum import Enum
from typing import Protocol, TYPE_CHECKING, runtime_checkable

from .AEFlowOutput import AEFlowOutput, AE_OUT_DATA
from .AEFlowInfo import AE_IDENT, AE_CONTENT
from .AEFlowInput import AEFlowStatus

if TYPE_CHECKING:
    from .AEFlowInterface import AEFlowInterface

logger = logging.getLogger(__name__)


class AEFlowCompletEvent(str, Enum):
    """Flow 完成事件：区分完成后的后续动作"""
    start = "start"            # 普通完成
    error = "error"            # 完成但出现错误


@runtime_checkable
class AEFlowDelegate(Protocol):
    """Flow 委托协议：Flow 内部信息向外流转的出口"""

    # 添加子 flow；返回是否成功
    def add_flow(self, flow: 'AEFlowInterface') -> bool:
        ...

    # 发送请求载荷（无返回值）
    def flow_send_request(self, payload) -> None:
        ...

    # 接收 flow 完成结果
    def receive_flow_complete(self, flowOutput: 'AEFlowOutput') -> bool:
        ...



class AEFlowDelegateImpl(AEFlowDelegate):
    """AEFlowDelegate 协议方法的实例实现（mixin）。

    提供 flow_send_request / add_flow / on_flow_start 的实例实现。
    """

    # ==================== 接口方法实现（add_flow）====================

    # 启动 flow：切到 processing；flowInput 非空时置 input
    def on_flow_start(self, flowInput=None) -> bool:
        if self.status == AEFlowStatus.processing:
            return False  # 已开始，不重复启动
        self.status = AEFlowStatus.processing
        if flowInput is not None:
            self.input = flowInput
        return True

    # 接收 flow 完成通知，按 ident 路由
    def receive_flow_complete(self, flowOutput: 'AEFlowOutput') -> bool:
        logger.info("[FLOW] %s delegate.receive_flow_complete: self.ident=%s flowOutput.ident=%s match=%s",
                    type(self).__name__, self.ident, flowOutput.ident, flowOutput.ident == self.ident)
        # 结果是本 flow 要处理的：父处理（全完成 summarize / 未全完成 nextFlow）
        if flowOutput.ident == self.ident:
            flows = self.sub_flow_manager.all_flows()
            if self.sub_flow_manager.is_all_complete():
                logger.info("[FLOW] %s on_sub_flows_complete: ident=%s deepth=%s", type(self).__name__, self.ident, self.deepth)
                self.on_sub_flows_complete()
            else:
                logger.info("[%s][d=%s] 子 flow 未全部完成: %d/%d",
                            self.title, self.deepth,
                            sum(1 for f in flows if f.status == AEFlowStatus.complete),
                            len(flows))
                next_flow = self.sub_flow_manager.next_flow()
                if next_flow is not None:
                    next_flow.on_flow_start()
            return True

        # 不是本 flow 要处理的：按 ident 获取子 flow，获取到则直接传递给它
        sub_flow = self.sub_flow_manager.get_flow(flowOutput.ident)
        if sub_flow is not None:
            return sub_flow.receive_flow_complete(flowOutput)
        # 未获取到：不处理
        return False

    # 添加子 flow：delegate 设为本 flow，层级与保存交 AESubFlowManager 处理；返回是否成功
    def add_flow(self, sub_flow) -> bool:
        sub_flow.set_delegate(self)
        result = self.sub_flow_manager.add_flow(sub_flow, self.deepth + 1)
        logger.info(
            "%s add_flow %s",
            self.flow_description(),
            sub_flow.flow_description(),
        )
        return result
    
    # ==================== 协议方法实现（AEFlowDelegate）====================

    # 发送请求载荷；中间转发层加本级目标作为发起方的上下文约束，用 ident 包装 out_schema 向上转发
    def flow_send_request(self, payload) -> None:
        if self.delegate is None:
            raise RuntimeError("AEFlow delegate 未设置，无法发送请求")
        # 每层加本级目标：发起方作本次请求目标，中间转发层作发起方上下文约束
        goal = self.input.get_target() if self.input is not None else ""
        if goal:
            if payload.deepth == self.deepth:
                payload.add_system_message(f"第 {self.deepth} 级目标：{goal}", 0)
            else:
                payload.add_system_message(f"第 {self.deepth} 级目标：{goal}。此目标不作为问题，只是对第 {payload.deepth} 级目标上下文的约束", 0)
        payload.out_schema = {
            AE_IDENT: self.ident,
            AE_OUT_DATA: payload.out_schema,
        }
        self.delegate.flow_send_request(payload)

    # ==================== 结果汇总编排 ====================

    # 所有子 flow 完成时：整理子结果完成本 flow（仅 flow 控制）
    def on_sub_flows_complete(self) -> None:
        flows = self.sub_flow_manager.all_flows()
        logger.info(
            "[%s][d=%s] 子 flow 全部完成 %d/%d，整理结果完成本 flow",
            type(self).__name__, self.deepth, len(flows), len(flows),
        )
        results = []
        for f in flows:
            r = f.output.outResult or ""
            if r:
                results.append(r)
        self.flow_complete({AE_IDENT: self.ident, AE_CONTENT: "\n".join(results)})
