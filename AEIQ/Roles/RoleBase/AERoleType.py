from WorkFlows.FlowWork.AEFlowInfo import AE_TITLE, AE_RESPONSIBILITY
from dataclasses import dataclass
from enum import Enum

# LLM 消息 dict 的字段名
AE_ROLE = "role"


class AEConentRole(Enum):
    SYSTEM = "system"
    USER = "user"


class AEAction(str, Enum):
    """LLM 可自主选择的动作。"""
    clarify_role = "clarify_role"       # 明确角色身份与能力范围
    optimize_goal = "optimize_goal"     # 优化目标（含成功标准/约束）
    gather_context = "gather_context"   # 获取背景信息
    execute_script = "execute_script"   # 程序化获取/处理
    decompose = "decompose"             # 拆解为子任务
    verify = "verify"                   # 任务完成验证
    complete = "complete"               # 汇总子结果并输出最终结论
    answer = "answer"                   # LLM 直接作答（简单问题旁路终态）


class AEFlowRole(Enum):
    """Flow 角色类型。"""
    expert = "expert"
    workgroup = "workgroup"
    employee = "employee"
    task = "task"
    llm = "llm"
    script = "script"


@dataclass(frozen=True)
class AERoleParamInfo:
    """单个 Flow 角色的参数信息。"""
    role: AEFlowRole
    title: str
    responsibility: str
    workflow_rule: str = ""

    def to_map(self) -> dict:
        return {
            "role": self.role.value,
            AE_TITLE: self.title,
            AE_RESPONSIBILITY: self.responsibility,
            "workflow_rule": self.workflow_rule,
        }


# ==================== 角色铁律（随 role_brief 拼接）====================
AE_ROLE_IRON_LAW = (
    "【铁律】仔细阅读问题，不得给出简单、敷衍或弱智回答。"
    "简单或指向明确的问题可直接分析作答；复杂问题须先研判自身能否独立解决——"
    "若不能（需外部数据或实时信息），必须通过工具拉取网络实时信息或数据来补充与研判，"
    "确保结论完整准确，不得凭空臆造或敷衍。必须能给出答案。"
)
AE_ROLE_IRON_LAW_NO_TOOL = (
    "【铁律】仔细阅读问题，不得给出简单、敷衍或弱智回答。"
    "简单或指向明确的问题可直接分析作答；复杂问题须先研判自身能否独立解决——"
    "若不能（需外部数据或实时信息），应交由能使用工具的其他角色处理，"
    "确保结论完整准确，不得凭空臆造或敷衍。必须能给出答案。"
)

_IRON_LAW_TOOL_ROLES: set = {AEFlowRole.employee, AEFlowRole.task, AEFlowRole.script}


def get_role_iron_law(role) -> str:
    if role in _IRON_LAW_TOOL_ROLES:
        return AE_ROLE_IRON_LAW
    return AE_ROLE_IRON_LAW_NO_TOOL
