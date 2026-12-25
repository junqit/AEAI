"""
DeepSeek API 模型类
封装 DeepSeek API 的调用、配置和资源管理

key 与接口访问参照 zhipu：复用同一内部网关与同一 auth_token，
通过 OpenAI 兼容的 /v1/chat/completions 接口访问，并附带
X-Model-Provider-Id: ppio 头指定网关后端供应商，模型名替换为 deepseek-v4.1-flash。
"""
import json
import requests
import time
import logging
from typing import Optional, List, Dict, Any, Callable

from ..AELLMInterface import AELLMInterface
from common.llm_utils import (
    split_system_messages,
    fire_progress,
    parse_content_json,
)

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# OpenAI 兼容流式响应：数据行前缀与结束标记
SSE_DATA_PREFIX = "data:"
SSE_DONE = "[DONE]"


class _StreamIncomplete(Exception):
    """流式响应未正常结束（未收到结束标记）时抛出，触发重试"""
    pass


class AEDeepSeekModel(AELLMInterface):
    """DeepSeek API 模型封装类"""

    # 使用的模型名，由模型内部决定
    DEFAULT_MODEL = "deepseek-v4.1-flash"
    # 仅用于进度上报；请求体不携带 max_tokens，以接口默认值为准
    MAX_TOKENS = 1_000_000
    # 网关后端供应商
    PROVIDER_ID = "ppio"

    def __init__(self, base_url: str = None, auth_token: str = None):
        """
        初始化 DeepSeek 模型

        Args:
            base_url: API 基础 URL（内部网关 OpenAI 兼容入口）
            auth_token: 认证 token（与 Zhipu 共用同一 key）
        """
        self.base_url = base_url or "https://api.llm.mioffice.cn"
        self.auth_token = auth_token or ""
        self.is_loaded = False
        logger.info(f"🚀 初始化 DeepSeek 模型 - base_url={self.base_url}")

    def load(self):
        """加载 DeepSeek API 配置；配置验证失败时抛出异常"""
        if self.is_loaded:
            logger.info("DeepSeek API 已配置，跳过重复加载")
            return

        try:
            logger.info("🔄 开始加载 DeepSeek API 配置...")
            if not self.base_url:
                raise ValueError("base_url 不能为空")
            if not self.auth_token:
                raise ValueError("auth_token 不能为空")

            self.is_loaded = True
            logger.info(f"✅ DeepSeek API 配置成功 - base_url={self.base_url}")

        except Exception as e:
            logger.error(f"❌ DeepSeek API 配置失败: {str(e)}", exc_info=True)
            self.cleanup()
            raise

    # 消费流式响应：累加 content 与 reasoning_content 分片，拼回与非流式一致的响应结构。
    # 按字节读取每一行再显式用 UTF-8 解码：网关的流式响应不声明字符集，按 requests 默认编码解码会把中文读成乱码，
    # 乱码中的个别字节还会被当作换行，导致分片被截断而丢失
    def _consume_stream(self, response, model: str, max_tokens: int,
                        think_process: Optional[Callable[[Dict[str, Any]], None]],
                        delta_process: Optional[Callable[[Dict[str, Any]], None]]) -> Dict[str, Any]:
        text: List[str] = []
        thinking: List[str] = []
        usage: Dict[str, Any] = {}
        finished = False

        for raw_line in response.iter_lines():
            if not raw_line:
                continue
            line = raw_line.decode("utf-8")
            if not line.startswith(SSE_DATA_PREFIX):
                continue
            data = line[len(SSE_DATA_PREFIX):].strip()
            if data == SSE_DONE:
                finished = True
                break
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                # 跳过无法解析的分片并记录，避免单行异常中断整条流
                logger.warning("⚠️ DeepSeek 跳过无法解析的流式分片 - %s", data[:200])
                continue
            if chunk.get("usage"):
                usage.update(chunk["usage"])
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("reasoning_content"):
                    thinking.append(delta["reasoning_content"])
                    fire_progress(think_process, "".join(thinking), max_tokens, False)
                if delta.get("content"):
                    text.append(delta["content"])
                    fire_progress(delta_process, "".join(text), max_tokens, False)
                if choice.get("finish_reason"):
                    finished = True

        if not finished:
            raise _StreamIncomplete("未收到结束标记")

        full_text = "".join(text)
        # 流正常结束：回调一次最终结果（final=True），与非流式模型契约一致
        fire_progress(delta_process, full_text, max_tokens, True)
        return {"model": model, "choices": [{"message": {"role": "assistant", "content": full_text}}], "usage": usage}

    def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        think_process: Optional[Callable[[Dict[str, Any]], None]] = None,
        delta_process: Optional[Callable[[Dict[str, Any]], None]] = None,
        max_tokens: int = None,
    ) -> Dict[str, Any]:
        if not self.is_loaded:
            self.load()

        # 模型名与 max_tokens 均由模型内部决定
        model = self.DEFAULT_MODEL
        max_tokens = max_tokens or self.MAX_TOKENS

        # 将 system/context 角色消息合并为一条 system 消息放在最前，避免出现连续 user 消息
        system_text, messages = split_system_messages(messages)
        if system_text:
            messages = [{"role": "system", "content": system_text}] + messages

        from datetime import datetime
        start_time = datetime.now()

        url = f"{self.base_url}/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.auth_token}",
            "X-Model-Provider-Id": self.PROVIDER_ID,
            "Content-Type": "application/json",
        }
        # 请求体与接口示例一致，不携带 max_tokens
        payload = {"model": model, "messages": messages, "temperature": temperature, "stream": True}

        # 请求/响应内容由 AEBaseProvider.generate 统一打印，模型层不再输出

        # 最多重试 10 次（429 限流 / 5xx / 网络异常 / 流中断等），全部失败则返回失败
        MAX_RETRY = 10
        backoff = 1.0
        last_error = "未知错误"
        for attempt in range(1, MAX_RETRY + 1):
            try:
                # 连接超时 10s，单次读取间隔超时 60s（token 持续流入即不会触发）
                response = requests.post(url, headers=headers, json=payload, timeout=(10, 60), stream=True)
                try:
                    if response.status_code != 200:
                        last_error = f"status={response.status_code}, error={response.text[:200]}"
                        # 4xx 客户端错误（除 429 限流外）不可重试——请求体过大(413)/参数错误(400)等，重试无意义
                        if 400 <= response.status_code < 500 and response.status_code != 429:
                            logger.error("❌ DeepSeek API 不可重试的客户端错误 - %s", last_error)
                            return {"result": None, "error": f"请求失败（不可重试）: {last_error}", "usage": {}}
                        raise RuntimeError(last_error)
                    # 网关返回的内容为 UTF-8，流式响应的 Content-Type 未声明字符集
                    response.encoding = "utf-8"
                    result = self._consume_stream(response, model, max_tokens, think_process, delta_process)
                finally:
                    response.close()
                elapsed = (datetime.now() - start_time).total_seconds()
                logger.info(f"✅ DeepSeek API 调用成功 - model={model}, elapsed={elapsed:.2f}s, status=200, attempt={attempt}")
                return {"result": self._parse_content(result), "usage": result.get("usage", {})}
            except Exception as e:
                last_error = f"{type(e).__name__}: {e}"
                logger.warning("⚠️ DeepSeek 调用失败将重试 - attempt=%d/%d, %.1fs 后重试, error=%s",
                               attempt, MAX_RETRY, backoff, last_error)

            if attempt < MAX_RETRY:
                time.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

        elapsed = (datetime.now() - start_time).total_seconds()
        logger.error(f"❌ DeepSeek API 重试 {MAX_RETRY} 次仍失败 - elapsed={elapsed:.2f}s, last_error={last_error}")
        return {"result": None, "error": f"请求失败（重试 {MAX_RETRY} 次）: {last_error}", "usage": {}}

    def _extract_content(self, result: Dict[str, Any]) -> str:
        """从 OpenAI 兼容响应中提取内容文本。"""
        if isinstance(result, dict):
            choices = result.get("choices")
            if isinstance(choices, list) and choices:
                content = (choices[0].get("message") or {}).get("content")
                if content is not None:
                    return content
            if "content" in result:
                content = result["content"]
                if isinstance(content, list):
                    parts = []
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
                            parts.append(block["text"])
                    if parts:
                        return "".join(parts)
                    if content:
                        return str(content[0])
                elif isinstance(content, str):
                    return content
            elif "text" in result:
                return result["text"]
            elif "response" in result:
                return result["response"]
        return str(result)

    def _parse_content(self, result: Dict[str, Any]):
        """从响应中提取 content 文本并解析为 JSON（dict/list），解析失败返回原文。"""
        return parse_content_json(self._extract_content(result))

    def get_status(self) -> dict:
        """
        获取模型状态

        Returns:
            dict: 包含模型状态信息的字典
        """
        return {
            "base_url": self.base_url,
            "is_loaded": self.is_loaded,
            "api_type": "deepseek"
        }

    def cleanup(self):
        """清理资源"""
        self.is_loaded = False


# 全局单例实例
_deepseek_model_instance: Optional[AEDeepSeekModel] = None


def get_deepseek_model(base_url: str = None, auth_token: str = None) -> AEDeepSeekModel:
    """
    获取 DeepSeek 模型单例实例

    Args:
        base_url: API 基础 URL（仅首次调用时有效）
        auth_token: 认证 token（仅首次调用时有效）

    Returns:
        AEDeepSeekModel: DeepSeek 模型实例
    """
    global _deepseek_model_instance
    if _deepseek_model_instance is None:
        _deepseek_model_instance = AEDeepSeekModel(base_url, auth_token)
    return _deepseek_model_instance


def cleanup_deepseek_model():
    """清理全局 DeepSeek 模型实例"""
    global _deepseek_model_instance
    if _deepseek_model_instance is not None:
        _deepseek_model_instance.cleanup()
        _deepseek_model_instance = None
