from enum import Enum

# LLM 消息 dict 的字段名
AE_ROLE = "role"


class AEConentRole(Enum):
    SYSTEM = "system"
    USER = "user"
