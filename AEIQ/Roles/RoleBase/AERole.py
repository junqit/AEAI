"""AERole - 角色 Flow 基类（角色属性 + 上下文 hook）。

持有 born_action，继承全部 action 维度能力 mixin（AETargetCapability / AEActionCatalog / AEActionClarify /
AEActionOptimize / AEActionComplete / AEActionAnswer），由 AERole 统一组合使用。
各 action 继承 AEFlow；title/responsibility 由 AEActionClarify 自带。提供 role_brief / flow_description / flow_complete_info hook。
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
    """角色 Flow 基类：持有 born_action，继承全部 action 维度能力 mixin，
    提供角色上下文 hook（role_brief/flow_description/flow_complete_info）。title/responsibility 由 AEActionClarify 自带。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.born_action: Optional[AEActionInfo] = None

    # ==================== 角色上下文 hook（供 on_sub_flows_complete 调用）====================

    # 覆写：在基类基础上前置 [title]，不存在项不输出
    def flow_description(self) -> str:
        parts = []
        if self.title:
            parts.append(f"[{self.title}]")
        parts.append(super().flow_description())
        return "".join(parts)

    # 组装身份与能力范围描述
    def role_brief(self) -> str:
        parts = []
        if len(self.title) > 0:
            parts.append(f"你的身份：{self.title}")
        if len(self.responsibility) > 0:
            parts.append(f"你的职责：{self.responsibility}")
        if len(parts) == 0:
            return ""
        return "\n".join(parts)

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
