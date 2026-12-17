"""AERoleGather - 背景确认能力 mixin。

生成总目标后确认是否可拆解为多个子目标——可拆解（>= 2）则派子 flow，不可拆解（< 2，原子）则 orchestrate。
"""
import logging

from Tools.Excutor.AERuntimeExcutor import AEFunctional
from Roles.RoleBase.AERole import AERole
from Roles.RoleBase.Capability.AEDecomposeCapability import AEDecomposeCapability
from Roles.RoleBase.AEAction.AEActionInfo import AEActionInfo

logger = logging.getLogger(__name__)


class AERoleGatherFunction(AEFunctional):
    """背景确认回包功能性方法名。"""
    receive_gather_target = "receive_gather_target"   # 根因生成目标回包接收
    handle_gather_decompose = "handle_gather_decompose"   # 拆解确认回包（可拆解→子 flow；不可拆解→orchestrate）


class AERoleGather(AEDecomposeCapability, AERole):
    """背景确认能力 mixin：生成总目标后确认是否可拆解——可拆解则派子 flow，不可拆解则 orchestrate。"""

    # gather_context：根据【当前任务】判断，原子任务不拆解、非原子才拆为多个二级子任务
    def do_gather(self, action_result: AEActionInfo) -> None:
        self.requestTargetFromReason(AERoleGatherFunction.receive_gather_target)

    # 接收根因生成目标回包，写入 goal 后请求确认是否可拆解为多个子目标（经 funcationkey 路由到本方法）
    def receive_gather_target(self, data) -> bool:
        if not self.apply_target_from_data(data):
            logger.warning("[%s][d=%s] 根因生成目标失败", self.title, self.deepth)
            self.flow_complete("目标生成失败")
            return True
        self.request_decompose(AERoleGatherFunction.handle_gather_decompose)
        return True

    # 接收拆解回包：0→complete；1→更新 goal + orchestrate；2+→start_subflows
    def handle_gather_decompose(self, data) -> bool:
        targets = self.parse_tasks(data)
        if not targets:
            self.flow_complete("无可执行任务")
            return True
        if len(targets) == 1:
            self.input.set_goal(targets[0])
            self.orchestrate()
            return True
        self.start_subflows(self.targets_to_subflows(targets))
        return True
