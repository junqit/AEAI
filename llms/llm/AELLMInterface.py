"""
AELLMInterface - 所有 LLM 模型类的统一接口。

各模型类继承本类，并且只实现 generate 一个方法；请求参数、进度回调与返回结构以本文件为准。
"""
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional


class AELLMInterface(ABC):
    """LLM 模型接口：所有 LLM 都只实现 generate。"""

    @abstractmethod
    def generate(
        self,
        messages: List[Dict[str, str]],
        auth_key: str,
        temperature: float = 0.7,
        think_process: Optional[Callable[[Dict[str, Any]], None]] = None,
        delta_process: Optional[Callable[[Dict[str, Any]], None]] = None,
        max_tokens: int = None,
    ) -> Dict[str, Any]:
        """
        发送一次对话请求并返回结果。

        Args:
            messages: 对话消息列表，每条消息含 role 与 content
            auth_key: 访问 LLM 的密钥，必传，由调用方在每次请求时提供；为空时抛出 ValueError
            temperature: 采样温度
            think_process: 思考内容的进度回调。流式模型每收到一段思考内容回调一次
            delta_process: 回答内容的进度回调。流式模型每收到一段回答内容回调一次，结束时以完整回答再回调一次；
                非流式模型只在拿到完整回答后回调一次。进度信息结构见 common.llm_utils.make_progress_info
            max_tokens: 单次输出上限；为 None 时使用模型内部设置的默认值

        Returns:
            dict: 成功时为 {"result": 回复内容, "usage": 用量信息}，其中回复内容能解析为 JSON 时为 dict 或 list，
                否则为原文；失败时为 {"result": None, "error": 失败原因, "usage": {}}
        """
        raise NotImplementedError
