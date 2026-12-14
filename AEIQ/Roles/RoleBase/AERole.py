"""AERole - 角色 Flow 基类（角色属性 + 上下文 hook）。

持有 born_action，继承全部 action 维度能力 mixin（AEActionTarget / AEActionCatalog / AEActionClarify /
AEActionOptimize / AEActionComplete / AEActionAnswer），由 AERole 统一组合使用。
各 action 继承 AEFlow；title/responsibility 由 AEActionClarify 自带。提供 role_brief / flow_description / flow_complete_info hook。
"""
import logging
from typing import Optional

from WorkFlows.FlowWork.AEFlow import AEFlow
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo
from Roles.RoleBase.AEAction.AEActionTarget import AEActionTarget
from Roles.RoleBase.AEAction.AEActionCatalog import AEActionCatalog
from Roles.RoleBase.AEAction.AEActionClarify import AEActionClarify
from Roles.RoleBase.AEAction.AEActionOptimize import AEActionOptimize
from Roles.RoleBase.AEAction.AEActionComplete import AEActionComplete
from Roles.RoleBase.AEAction.AEActionAnswer import AEActionAnswer

logger = logging.getLogger(__name__)


class AERole(AEActionTarget, AEActionCatalog, AEActionClarify, AEActionOptimize, AEActionComplete, AEActionAnswer, AEFlow):
    """角色 Flow 基类：持有 born_action，继承全部 action 维度能力 mixin，
    提供角色上下文 hook（role_brief/flow_description/flow_complete_info）。title/responsibility 由 AEActionClarify 自带。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.born_action: Optional[AEActionInfo] = None

    # 决策回包 AEFunction（子类覆写：AEOrchestrator 设为 receive_catalog_then_decision）
    decision_ae_function = None

    # 子 flow 全完成时进入决策循环（确保 action catalog 就绪后发决策请求）。
    # 有未完成子 flow 时不推进，等 on_sub_flows_complete 回调再进，避免子 flow 并行期间重复决策。
    def orchestrate(self) -> None:
        if not self.sub_flow_manager.is_all_complete():
            return
        if self.decision_ae_function is not None:
            self.request_action_catalog(self.decision_ae_function)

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
            parts.append(f"身份：{self.title}")
        if len(self.responsibility) > 0:
            parts.append(f"能力范围：{self.responsibility}")
        if len(parts) == 0:
            return ""
        return "".join(parts)

    # 在基类 info 上补 deepth，供树形呈现
    def flow_complete_info(self) -> dict:
        info = super().flow_complete_info()
        info["deepth"] = self.deepth
        return info
