"""AERole - 角色 Flow 基类（角色属性 + 上下文 hook）。

继承全部 action 维度能力 mixin（AETargetCapability / AEActionCatalog / AEActionClarify /
AEActionOptimize / AEActionComplete），由 AERole 统一组合使用；born_action 由 AEActionBase 持有。
各 action 继承 AEActionBase；提供 flow_complete_info hook。
"""
import logging

from WorkFlows.FlowWork.AEFlow import AEFlow
from Roles.RoleBase.Capability.AETargetCapability import AETargetCapability
from Roles.RoleBase.AEAction.AEActionCatalog import AEActionCatalog
from Roles.RoleBase.AEAction.AEActionClarify import AEActionClarify
from Roles.RoleBase.AEAction.AEActionOptimize import AEActionOptimize
from Roles.RoleBase.AEAction.AEActionComplete import AEActionComplete

logger = logging.getLogger(__name__)


class AERole(AETargetCapability, AEActionCatalog, AEActionClarify, AEActionOptimize, AEActionComplete, AEFlow):
    """角色 Flow 基类：继承全部 action 维度能力 mixin，提供 flow_complete_info hook。"""

    # ==================== 角色上下文 hook（供 on_sub_flows_complete 调用）====================

    # 在基类 info 上补 deepth 与 bornAction，供树形呈现
    def flow_complete_info(self) -> dict:
        info = super().flow_complete_info()
        info["deepth"] = self.deepth
        born_action = self.get_born_action()
        if born_action is not None:
            info["bornAction"] = {
                "action": born_action.action.value,
                "reason": born_action.reason,
            }
        else:
            info["bornAction"] = None
        return info
