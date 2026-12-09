"""AERole - 角色信息属性基类（继承 AEFlow，角色即 flow）。

持有角色相关属性（role / title / responsibility），经 cooperative __init__ 初始化。
"""
import logging
from typing import Optional

from WorkFlows.FlowWork.AEFlow import AEFlow
from Roles.RoleBase.AERoleType import AERoleParamInfo, AEAction
from Roles.RoleBase.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AERole(AEFlow):
    """角色信息属性基类（继承 AEFlow，角色即 flow）：持有角色相关属性，经 cooperative __init__ 初始化。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.role: Optional[AERoleParamInfo] = None
        self.title: str = ""
        self.responsibility: str = ""
        self.born_action: Optional[AEActionInfo] = None
