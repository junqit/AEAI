"""
AE LLM 共享枚举定义（单一来源）

llms 服务与 AEIQ 服务均从此处导入 AELLMType / AELLMInputType / AELLMOutputFormat，
避免在多个服务内重复定义导致漂移。
"""
from enum import Enum


class AELLMType(Enum):
    """LLM 类型。整体保留，当前不参与请求的处理。"""
    CLAUDE = "claude"
    CHATGPT = "chatgpt"
    DEEPSEEK = "deepseek"
    GEMINI = "gemini"
    ZHIPU = "zhipu"
    QWEN = "qwen"


class AELLMInputType(Enum):
    """LLM 请求的类型，按请求内容区分：1 文字，2 图片，3 视频。"""
    text = "text"
    image = "image"
    video = "video"


class AELLMOutputFormat(Enum):
    """LLM 输出的格式：1 文字，2 图片，3 视频。"""
    text = "text"
    image = "image"
    video = "video"
