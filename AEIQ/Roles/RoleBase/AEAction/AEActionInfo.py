"""AEActionInfo - born_action 信息包装。

持有父 flow 选定的 action 与决策原因，随子 flow 创建时传入。
"""
from dataclasses import dataclass
from typing import Optional

from Roles.RoleBase.AEAction.AEActionType import AEAction


@dataclass
class AEActionInfo:
    """父 flow 选择 born_action 时的信息：action + reason。"""

    _action: Optional[AEAction] = None
    _reason: str = ""

    def __init__(self, action: Optional[AEAction] = None, reason: str = ""):
        self._action = action
        self._reason = reason

    @property
    def action(self) -> Optional[AEAction]:
        return self._action

    @property
    def reason(self) -> str:
        return self._reason

    @property
    def has_action(self) -> bool:
        return self._action is not None

    @classmethod
    def from_data(cls, data) -> "AEActionInfo":
        """从决策回包 data 解析 action/reason；action 无效或缺失时 action=None。"""
        if not isinstance(data, dict):
            data = {}
        action_str = str(data.get("action", "") or "").strip()
        reason = str(data.get("reason", "") or "").strip()
        try:
            action = AEAction(action_str) if action_str else None
        except ValueError:
            action = None
        return cls(action=action, reason=reason)
