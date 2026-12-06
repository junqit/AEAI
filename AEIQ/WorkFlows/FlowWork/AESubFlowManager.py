"""AESubFlowManager - 子 flow 管理器。

保存父 flow 下的全部子 flow（按 ident），并负责子 flow 的添加。
"""
from typing import Dict, List, Optional, TYPE_CHECKING

from .AEFlowInput import AEFlowStatus

if TYPE_CHECKING:
    from .AEFlowInterface import AEFlowInterface


class AESubFlowManager:
    """
    子 flow 管理器

    职责：
    1. 保存父 flow 下的全部子 flow
    2. 添加子 flow（设 deepth、按 ident 存入）
    3. 按 ident 获取子 flow、获取下一个待启动的子 flow、返回全部子 flow、判断是否全部已完成
    """

    def __init__(self):
        self._flows: Dict[str, "AEFlowInterface"] = {}

    # 添加子 flow：设 deepth、按 ident 存入；返回是否成功
    def add_flow(self, sub_flow: "AEFlowInterface", deepth: int) -> bool:
        sub_flow.deepth = deepth
        self._flows[sub_flow.ident] = sub_flow
        return True

    # ==================== 子 flow 查询 ====================

    # 按 ident 获取子 flow，无则 None
    def get_flow(self, ident: str) -> Optional["AEFlowInterface"]:
        return self._flows.get(ident)

    # 返回首个 default 状态的子 flow，无则 None
    def next_flow(self) -> Optional["AEFlowInterface"]:
        for flow in self._flows.values():
            if flow.status == AEFlowStatus.default:
                return flow
        return None

    # 是否全部子 flow 都已完成
    def is_all_complete(self) -> bool:
        return all(flow.status == AEFlowStatus.complete for flow in self._flows.values())

    # 返回全部子 flow
    def all_flows(self) -> List["AEFlowInterface"]:
        return list(self._flows.values())
