"""AERole - 角色信息属性基类（继承 AEFlow，角色即 flow）。

持有角色相关属性（role / title / responsibility），经 cooperative __init__ 初始化。
"""
import logging
from typing import Optional

from WorkFlows.FlowWork.AEFlow import AEFlow
from Roles.RoleBase.AERoleType import AERoleParamInfo, AEAction

logger = logging.getLogger(__name__)


class AERole(AEFlow):
    """角色信息属性基类（继承 AEFlow，角色即 flow）：持有角色相关属性，经 cooperative __init__ 初始化。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 角色层级：None 表示未归属分解层级；非 None 表示归属具体层级。
        self.role: Optional[AERoleParamInfo] = None
        # ----- 角色信息（角色专属）-----
        self.title: str = ""             # 职称
        self.responsibility: str = ""    # 职责要求
        # 创建本 flow 的 action（action subFlow 由父 flow 选 action 创建并设 born_action；
        # decompose 子任务无 born_action，独立自主决策；根 flow 为 None）
        self.born_action: Optional[AEAction] = None
        # 父 flow 选择 born_action 时的决策原因（随 action 交给本 flow，如 gather_context 依据它生成背景目标）
        self.born_reason: str = ""
