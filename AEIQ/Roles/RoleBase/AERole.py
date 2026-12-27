"""AERole - 角色 Flow 基类（角色属性 + 上下文 hook）。

持有 born_action，继承全部 action 维度能力 mixin（AETargetCapability / AEActionCatalog / AEActionClarify /
AEActionOptimize / AEActionComplete / AEActionAnswer），由 AERole 统一组合使用。
各 action 继承 AEFlow；提供 flow_complete_info hook。
"""
import logging
from typing import Optional

from WorkFlows.FlowWork.AEFlow import AEFlow
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo
from Roles.RoleBase.Capability.AETargetCapability import AETargetCapability
from Roles.RoleBase.AEAction.AEActionCatalog import AEActionCatalog
from Roles.RoleBase.AEAction.AEActionClarify import AEActionClarify
from Roles.RoleBase.AEAction.AEActionOptimize import AEActionOptimize
from Roles.RoleBase.AEAction.AEActionComplete import AEActionComplete
from Roles.RoleBase.AEAction.AEActionAnswer import AEActionAnswer

logger = logging.getLogger(__name__)


class AERole(AETargetCapability, AEActionCatalog, AEActionClarify, AEActionOptimize, AEActionComplete, AEActionAnswer, AEFlow):
    """角色 Flow 基类：持有 born_action，继承全部 action 维度能力 mixin，提供 flow_complete_info hook。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.born_action: Optional[AEActionInfo] = None

    # ==================== 角色上下文 hook（供 on_sub_flows_complete 调用）====================

    # 在基类 info 上补 deepth 与 bornAction，供树形呈现
    def flow_complete_info(self) -> dict:
        info = super().flow_complete_info()
        info["deepth"] = self.deepth
        if self.born_action is not None and self.born_action.has_action:
            info["bornAction"] = {
                "action": self.born_action.action.value,
                "reason": self.born_action.reason,
            }
        else:
            info["bornAction"] = None
        return info
