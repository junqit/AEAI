"""
LLM Providers - LLM 提供商的实现

按请求类型提供 Provider：文字、图片、视频三种请求类型各对应一个 Provider。
每种请求类型由哪个 LLM 处理，在 INPUT_TYPE_LLM 中配置。
"""
from typing import Dict

from common.AELLMEnums import AELLMInputType, AELLMType
from .AEBaseProvider import AEBaseProvider
from .AEClaudeProvider import AEClaudeProvider
from .AEChatGPTProvider import AEChatGPTProvider
from .AEDeepSeekProvider import AEDeepSeekProvider
from .AEGeminiProvider import AEGeminiProvider
from .AEZhipuProvider import AEZhipuProvider
from .AEQwenProvider import AEQwenProvider

__all__ = [
    "AEBaseProvider",
    "AEClaudeProvider",
    "AEChatGPTProvider",
    "AEDeepSeekProvider",
    "AEGeminiProvider",
    "AEZhipuProvider",
    "AEQwenProvider",
    "INPUT_TYPE_LLM",
    "create_providers",
]

# 每种请求类型由哪个 LLM 处理；未列出的请求类型不提供服务
INPUT_TYPE_LLM = {
    AELLMInputType.text: AELLMType.ZHIPU,
    AELLMInputType.image: AELLMType.CLAUDE,
}

# 各 LLM 对应的 Provider
_LLM_PROVIDERS = {
    AELLMType.CLAUDE: AEClaudeProvider,
    AELLMType.CHATGPT: AEChatGPTProvider,
    AELLMType.DEEPSEEK: AEDeepSeekProvider,
    AELLMType.GEMINI: AEGeminiProvider,
    AELLMType.ZHIPU: AEZhipuProvider,
    AELLMType.QWEN: AEQwenProvider,
}


def create_providers() -> Dict[AELLMInputType, AEBaseProvider]:
    """按请求类型创建 Provider，返回 请求类型 -> Provider 的对照表。"""
    return {input_format: _LLM_PROVIDERS[llm_type]() for input_format, llm_type in INPUT_TYPE_LLM.items()}
