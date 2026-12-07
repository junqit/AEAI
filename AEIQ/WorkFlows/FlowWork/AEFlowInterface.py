"""
AEFlowInterface - Flow 接口协议 + AEFlowInterfaceImpl 实例实现（mixin），同文件组织。

- AEFlowInterface（Protocol）：声明所有 Flow 需遵循的 public 接口。
- AEFlowInterfaceImpl（mixin）：提供 public 接口的实例实现与内部回包路由。
"""
import logging
from typing import Protocol, runtime_checkable, TYPE_CHECKING, Optional

from .AEFlowOutput import AE_OUT_DATA
from .AEFlowInput import AEFlowStatus
from .AEFlowInfo import AE_IDENT, AE_CONTENT, AE_funcationkey
from .AEFlowDelegate import AEFlowCompletEvent

if TYPE_CHECKING:
    from .AEFlowDelegate import AEFlowDelegate

logger = logging.getLogger(__name__)


@runtime_checkable
class AEFlowInterface(Protocol):
    """Flow 接口协议，所有 flow 需遵循此协议进行实现"""

    ident: str
    status: 'AEFlowStatus'
    delegate: 'AEFlowDelegate'

    # ==================== Public 接口 ====================

    # 接收回包，按 ident 路由；返回是否成功路由
    def receive_response(self, data: dict) -> bool:
        ...

    # 完成本 flow：置 complete、赋值 outResult、通知父 flow
    def flow_complete(self, data: dict) -> bool:
        ...

    # 更新 flow 输入（不启动、不改状态）
    def update_flow_input(self, flowInput) -> bool:
        ...


class AEFlowInterfaceImpl(AEFlowInterface):
    """AEFlowInterfaceImpl 协议方法实现（mixin）。"""

    # ==================== Public 接口 ====================

    # 接收回包，按 ident 路由：命中自身交 flow_receive_response，命中子 flow 转发；返回是否成功路由
    def receive_response(self, data: dict) -> bool:
        logger.info("[FLOW] %s receive_response: self.ident=%s data.ident=%s",
                    type(self).__name__, self.ident, data.get(AE_IDENT) if isinstance(data, dict) else None)
        if not isinstance(data, dict):
            logger.error(
                "[d=%s] 收到的数据非 map，无法解析，以错误完成本 flow 闭环: %r",
                self.deepth, data,
            )
            self.flow_complete({AE_IDENT: self.ident, AE_CONTENT: "回包非 map，无法解析"}, AEFlowCompletEvent.error)
            return False

        ident = data.get(AE_IDENT)

        if ident == self.ident:
            return self.flow_receive_response(data)

        sub = self.sub_flow_manager.get_flow(ident)
        if sub is not None:
            return sub.receive_response(data.get(AE_OUT_DATA))

        logger.warning(
            "[FLOW] %s receive_response 返回 False: data.ident=%s 非本 flow(%s) 且不在子 flow 中",
            type(self).__name__, ident, self.ident,
        )
        return False

    # 置 complete、赋值 outResult，通知父 flow
    def flow_complete(self, out_schema: "Optional[dict]", event: "AEFlowCompletEvent" = AEFlowCompletEvent.start) -> bool:
        if self.status == AEFlowStatus.complete:
            logger.error(
                "[%s][d=%s] flow_complete 重复完成，忽略（幂等保护）: event=%s out_schema=%r",
                type(self).__name__, self.deepth, event, out_schema,
            )
            return True
        self.status = AEFlowStatus.complete
        answer = out_schema.get(AE_CONTENT, "") if isinstance(out_schema, dict) else ""
        self.output.outResult = answer
        self.output.source_ident = self.ident  # 记录返回本 output 的 flow（区别于 ident 路由目标）
        logger.info("[FLOW] %s flow_complete: ident=%s output.ident=%s delegate=%s",
                    type(self).__name__, self.ident, self.output.ident,
                    self.delegate.ident if self.delegate is not None else None)
        if self.delegate is not None:
            self.delegate.receive_flow_complete(self.output)
        return True

    # 更新 input（不启动、不改状态）
    def update_flow_input(self, flowInput) -> bool:
        self.input = flowInput
        return True

    # ==================== Private 内部方法 ====================

    # 按 out_schema 内 funcationkey 从 excutor 取方法执行；返回是否成功路由（公开模板方法，子类可覆写，须 return super()）
    def flow_receive_response(self, out_schema: "Optional[dict]") -> bool:
        if not isinstance(out_schema, dict):
            logger.error(
                "[d=%s] out_schema 非 map，以错误完成本 flow 避免卡死: %r",
                self.deepth, out_schema,
            )
            self.flow_complete({AE_IDENT: self.ident, AE_CONTENT: "回包非 map，无法处理"}, AEFlowCompletEvent.error)
            return False
        command = out_schema.get(AE_funcationkey)
        inner = out_schema.get(AE_OUT_DATA)
        logger.info("[FLOW] %s flow_receive_response: ident=%s command=%s keys=%s",
                    type(self).__name__, self.ident, command, list(out_schema.keys()) if isinstance(out_schema, dict) else None)
        if not self.excutor.contains(command):
            logger.error(
                "[d=%s] out_schema 内 funcationkey=%r 无效或缺失，以错误完成本 flow 避免卡死: %r",
                self.deepth, command, out_schema,
            )
            self.flow_complete({AE_IDENT: self.ident, AE_CONTENT: "回包 funcationkey 无效，无法路由处理"}, AEFlowCompletEvent.error)
            return False
        self.excutor.exec(command, inner)
        return True
