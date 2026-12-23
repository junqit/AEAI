"""
Zhipu (智谱) API 模型类
封装 Zhipu API 的调用、配置和资源管理

key 与接口访问参照 claude_provider：复用同一内部网关与同一 auth_token，
通过 Anthropic 兼容的 /v1/messages 接口访问，仅模型名替换为智谱 GLM 系列。
"""
import json
import requests
import time
import logging
from typing import Optional, List, Dict, Any, Callable

from AEAiLevel import AEAiLevel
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


class AEZhipuModel:
    """Zhipu (智谱) API 模型封装类"""

    # AI 级别 → 模型名映射，由模型内部自行判断
    # 模型名遵循内部网关命名约定，智谱 GLM 统一使用 zhipuai/glm-5.2
    MODEL_MAP = {
        AEAiLevel.default: "zhipuai/glm-5.2",
        AEAiLevel.middle: "zhipuai/glm-5.2",
        AEAiLevel.high: "zhipuai/glm-5.2",
    }
    DEFAULT_MODEL = "zhipuai/glm-5.2"
    # max_tokens 按 LLM 不同在模型内部设置
    MAX_TOKENS = 128000

    def __init__(self, base_url: str = None, auth_token: str = None):
        """
        初始化 Zhipu 模型

        Args:
            base_url: API 基础 URL（与 Claude 共用同一内部网关）
            auth_token: 认证 token（与 Claude 共用同一 key）
        """
        self.base_url = base_url or "http://model.mify.ai.srv/anthropic"
        self.auth_token = auth_token or "sk-psTx7IFlW79l67Or8JqLsBL0CqCtkhVlHoOMfRMts1Ugkdiu"
        self.is_loaded = False
        logger.info(f"🚀 初始化 Zhipu 模型 - base_url={self.base_url}")

    def _get_model_by_level(self, level: AEAiLevel) -> str:
        """
        根据 AI 级别选择 Zhipu 模型名（模型内部自行判断）

        Args:
            level: AI 级别

        Returns:
            str: 模型名称
        """
        return self.MODEL_MAP.get(level, self.DEFAULT_MODEL)

    def load(self):
        """
        加载 Zhipu API 配置

        Raises:
            Exception: 配置验证失败时抛出异常
        """
        if self.is_loaded:
            logger.info("Zhipu API 已配置，跳过重复加载")
            return

        try:
            logger.info("🔄 开始加载 Zhipu API 配置...")
            # 验证配置
            if not self.base_url:
                raise ValueError("base_url 不能为空")
            if not self.auth_token:
                raise ValueError("auth_token 不能为空")

            self.is_loaded = True
            logger.info(f"✅ Zhipu API 配置成功 - base_url={self.base_url}")

        except Exception as e:
            logger.error(f"❌ Zhipu API 配置失败: {str(e)}", exc_info=True)
            self.cleanup()
            raise

    def generate(
        self,
        messages: List[Dict[str, str]],
        level: AEAiLevel,
        temperature: float = 0.7,
        think_process: Optional[Callable[[Dict[str, Any]], None]] = None,
        delta_process: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        if not self.is_loaded:
            self.load()

        # 模型名与 max_tokens 均由模型内部根据 level 自行决定
        model = self._get_model_by_level(level)
        max_tokens = self.MAX_TOKENS

        # 将 system/context 角色消息提取为顶层 system，避免出现连续 user 消息
        system_text, messages = split_system_messages(messages)

        from datetime import datetime
        start_time = datetime.now()

        url = f"{self.base_url}/v1/messages"

        headers = {
            "x-api-key": self.auth_token,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json"
        }

        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": messages,
            "temperature": temperature,
        }
        if system_text:
            payload["system"] = system_text

        # 请求/响应内容由 AEBaseProvider.generate 统一打印，模型层不再输出

        # 最多重试 10 次（429 限流 / 5xx / 网络异常等），全部失败则返回失败
        MAX_RETRY = 10
        backoff = 1.0
        last_error = "未知错误"
        for attempt in range(1, MAX_RETRY + 1):
            try:
                response = requests.post(url, headers=headers, json=payload, timeout=60)
                elapsed = (datetime.now() - start_time).total_seconds()

                if response.status_code == 200:
                    result = response.json()
                    logger.info(f"✅ Zhipu API 调用成功 - model={model}, elapsed={elapsed:.2f}s, status=200, attempt={attempt}")
                    # 非流式：拿到完整结果后回调一次最终进度（final=True）
                    raw_text = self._extract_content(result)
                    fire_progress(delta_process, raw_text, max_tokens, True)
                    parsed_content = self._parse_content(result)
                    return {
                        "content": parsed_content,
                        "usage": result.get("usage", {}),
                    }

                last_error = f"status={response.status_code}, error={response.text[:200]}"
                # 4xx 客户端错误（除 429 限流外）不可重试——请求体过大(413)/参数错误(400)等，重试无意义
                if 400 <= response.status_code < 500 and response.status_code != 429:
                    logger.error(
                        "❌ Zhipu API 不可重试的客户端错误 - status=%s, error=%s",
                        response.status_code, response.text[:200],
                    )
                    return {"content": None, "error": f"请求失败（不可重试）: {last_error}", "usage": {}}
                logger.warning(
                    "⚠️ Zhipu 调用失败将重试 - status=%s, attempt=%d/%d, %.1fs 后重试, error=%s",
                    response.status_code, attempt, MAX_RETRY, backoff, response.text[:200],
                )
            except requests.exceptions.Timeout as e:
                last_error = f"请求超时: {e}"
                logger.warning("⚠️ Zhipu 请求超时将重试 - attempt=%d/%d, %.1fs 后重试: %s", attempt, MAX_RETRY, backoff, e)
            except requests.exceptions.ConnectionError as e:
                last_error = f"连接错误: {e}"
                logger.warning("⚠️ Zhipu 连接错误将重试 - attempt=%d/%d, %.1fs 后重试: %s", attempt, MAX_RETRY, backoff, e)
            except Exception as e:
                last_error = f"请求异常: {e}"
                logger.warning("⚠️ Zhipu 请求异常将重试 - attempt=%d/%d, %.1fs 后重试: %s", attempt, MAX_RETRY, backoff, e)

            if attempt < MAX_RETRY:
                time.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

        elapsed = (datetime.now() - start_time).total_seconds()
        logger.error(f"❌ Zhipu API 重试 {MAX_RETRY} 次仍失败 - elapsed={elapsed:.2f}s, last_error={last_error}")
        return {"content": None, "error": f"请求失败（重试 {MAX_RETRY} 次）: {last_error}", "usage": {}}

    def _extract_content(self, result: Dict[str, Any]) -> str:
        """从 Anthropic 兼容响应中提取内容文本。"""
        if isinstance(result, dict):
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
            "api_type": "zhipu"
        }

    def cleanup(self):
        """清理资源"""
        self.is_loaded = False


# 全局单例实例
_zhipu_model_instance: Optional[AEZhipuModel] = None


def get_zhipu_model(base_url: str = None, auth_token: str = None) -> AEZhipuModel:
    """
    获取 Zhipu 模型单例实例

    Args:
        base_url: API 基础 URL（仅首次调用时有效）
        auth_token: 认证 token（仅首次调用时有效）

    Returns:
        AEZhipuModel: Zhipu 模型实例
    """
    global _zhipu_model_instance
    if _zhipu_model_instance is None:
        _zhipu_model_instance = AEZhipuModel(base_url, auth_token)
    return _zhipu_model_instance


def cleanup_zhipu_model():
    """清理全局 Zhipu 模型实例"""
    global _zhipu_model_instance
    if _zhipu_model_instance is not None:
        _zhipu_model_instance.cleanup()
        _zhipu_model_instance = None
