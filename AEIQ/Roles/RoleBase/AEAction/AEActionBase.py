"""AEActionBase - born_action 信息包装与 action 能力 mixin 基类。

AEActionInfo：持有父 flow 选定的 action 与决策原因，随子 flow 创建时传入。
AEActionBase：各 action（角色信息 / 目标优化 / 完成汇总等）继承本类，统一以 AEFlowInfo 为 flow 基座，并持有 born_action
（父 flow 决策产生、要求本 flow 直接执行的 action，根 flow 为 None；经 set_born_action / get_born_action 访问，
set_born_action 同时按出生行动重新指定可用行动）；
各 action 自行定义 do_* 执行方法与回包方法（回包方法名常量放在各自的 AEFunctional 子类中）。
"""
from dataclasses import dataclass
from typing import Optional

from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo
from Roles.RoleBase.AEAction.AEActionType import AEAction


@dataclass(frozen=True)
class AEActionInfo:
    """父 flow 选择 born_action 时的信息：action + reason（两项必传，创建后不可修改）。"""

    action: AEAction
    reason: str

    @classmethod
    def from_data(cls, data) -> Optional["AEActionInfo"]:
        """从决策回包 data 解析 action/reason；action 无效或缺失时返回 None。"""
        if not isinstance(data, dict):
            data = {}
        action_str = str(data.get("action", "") or "").strip()
        reason = str(data.get("reason", "") or "").strip()
        try:
            action = AEAction(action_str)
        except ValueError:
            return None
        return cls(action=action, reason=reason)


class AEActionBase(AEFlowInfo):
    """action 能力 mixin 基类：持有 born_action，统一继承 AEFlowInfo，具体 action 在此基础上实现自己的 do_* 与回包方法。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 父 flow 决策产生、要求本 flow 直接执行的 action；根 flow 为 None
        self._born_action: Optional[AEActionInfo] = None

    # 设置 born_action（父 flow 创建子 flow 并指定其直接执行的 action 时调用），并按出生行动指定可用行动：
    # 背景确认（gather_context）开放 并行拆解 / 串行拆解 / 任务程序化；执行任务（execute_task）开放 串行拆解 / 任务程序化；
    # 其余出生行动保持构造时的默认行动
    def set_born_action(self, action_info: Optional[AEActionInfo]) -> None:
        self._born_action = action_info
        if action_info is None:
            return
        if action_info.action == AEAction.gather_context:
            self._remaining_actions = {AEAction.parallel_decompose, AEAction.serial_decompose, AEAction.program_task}
        elif action_info.action == AEAction.execute_task:
            self._remaining_actions = {AEAction.serial_decompose, AEAction.program_task}

    # 读取 born_action；根 flow 或尚未设置时为 None
    def get_born_action(self) -> Optional[AEActionInfo]:
        return self._born_action
