"""AERoleGather - 背景确认能力 mixin。

根据决策原因确认要获取的背景信息目标，回到决策循环由 LLM 选择获取方式。
"""
import logging

from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AERoleGatherFunction(AEFunctional):
    """背景确认回包功能性方法名。"""
    receive_gather_target = "receive_gather_target"   # 根因生成目标回包接收


class AERoleGather(AERole):
    """背景确认能力 mixin：根据决策原因确认要获取的背景信息目标，回到决策循环由 LLM 选择获取方式。"""

    # gather_context：根据【决策原因】确认要获取的背景信息目标
    def do_gather(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(AERoleGatherFunction.receive_gather_target)

    # 接收根因生成目标回包，写入 goal 后回到决策循环（经 funcationkey 路由到本方法）
    def receive_gather_target(self, data) -> bool:
        if not self.apply_target_from_data(data):
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("获取背景目标生成失败")
            return True
        self.orchestrate()
        return True
