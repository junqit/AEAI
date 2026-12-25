"""
AE ChatGPT Provider - OpenAI ChatGPT API 提供商
使用 AEGPTModel 进行数据请求
"""
from typing import Optional, Callable, Dict, Any
from .AEBaseProvider import AEBaseProvider
from common.AELLMEnums import AELLMType
from AEQuestion import AEQuestion
from llm.gpt.gpt import AEGPTModel


class AEChatGPTProvider(AEBaseProvider):
    """ChatGPT API 提供商"""
    LLM_TYPE = AELLMType.CHATGPT.value

    MAX_CONCURRENCY: int = 10

    def __init__(self):
        super().__init__()
        self._gpt = AEGPTModel()

    def load(self):
        self._gpt.load()
        self.is_loaded = True

    def _generate(self, question: AEQuestion,
                  think_process: Optional[Callable[[Dict[str, Any]], None]] = None,
                  delta_process: Optional[Callable[[Dict[str, Any]], None]] = None) -> dict:
        if not self.is_loaded:
            self.load()

        # 只传 messages 与 level，模型名与 max_tokens 由 AEGPTModel 内部决定
        result = self._gpt.generate(
            messages=self._prepare_messages(question),
            auth_key=self.auth_key,
            temperature=question.temperature,
            think_process=think_process,
            delta_process=delta_process,
        )

        if isinstance(result, dict) and "error" in result:
            raise Exception(result["error"])
        return result

    def cleanup(self):
        self._gpt.cleanup()
        self.is_loaded = False
