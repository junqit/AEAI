"""
Claude API 模型类
封装 Claude API 的调用、配置和资源管理
"""
import json
import requests
import logging
from typing import Optional, List, Dict, Any, Callable

from AEAiLevel import AEAiLevel
from common.llm_utils import split_system_messages, fire_progress, parse_content_json

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - [%(filename)s:%(lineno)d] - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)


class AEClaudeModel:
    """Claude API 模型封装类"""

    # AI 级别 → 模型名映射，由模型内部自行判断
    MODEL_MAP = {
        AEAiLevel.default: "ppio/pa/claude-haiku-4-5-20251001",
        AEAiLevel.middle: "ppio/pa/claude-sonnet-4-5-20250929",
        AEAiLevel.high: "ppio/pa/claude-opus-4-6"
    }
    DEFAULT_MODEL = "ppio/pa/claude-haiku-4-5-20251001"
    # max_tokens 按 LLM 不同在模型内部设置
    MAX_TOKENS = 128000

    def _get_model_by_level(self, level: AEAiLevel) -> str:
        """
        根据 AI 级别选择 Claude 模型名（模型内部自行判断）

        Args:
            level: AI 级别

        Returns:
            str: 模型名称
        """
        return self.MODEL_MAP.get(level, self.DEFAULT_MODEL)

    def __init__(self, base_url: str = None, auth_token: str = None):
        """
        初始化 Claude 模型

        Args:
            base_url: API 基础 URL
            auth_token: 认证 token
        """
        self.base_url = base_url or "http://model.mify.ai.srv/anthropic"
        self.auth_token = auth_token or "sk-psTx7IFlW79l67Or8JqLsBL0CqCtkhVlHoOMfRMts1Ugkdiu"
        self.is_loaded = False
        logger.info(f"🚀 初始化 Claude 模型 - base_url={self.base_url}")

    def load(self):
        """
        加载 Claude API 配置

        Raises:
            Exception: 配置验证失败时抛出异常
        """
        if self.is_loaded:
            logger.info("Claude API 已配置，跳过重复加载")
            return

        try:
            logger.info("🔄 开始加载 Claude API 配置...")
            # 验证配置
            if not self.base_url:
                raise ValueError("base_url 不能为空")
            if not self.auth_token:
                raise ValueError("auth_token 不能为空")

            self.is_loaded = True
            logger.info(f"✅ Claude API 配置成功 - base_url={self.base_url}")

        except Exception as e:
            logger.error(f"❌ Claude API 配置失败: {str(e)}", exc_info=True)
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

        try:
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

            # 6. 发送请求
            response = requests.post(url, headers=headers, json=payload, timeout=60)

            elapsed = (datetime.now() - start_time).total_seconds()

            # 7. 处理响应
            if response.status_code == 200:
                result = response.json()
                logger.info(f"✅ Claude API 调用成功 - model={model}, elapsed={elapsed:.2f}s, status=200")
                # 非流式：拿到完整结果后回调一次最终进度（final=True）
                raw_text = self._extract_content(result)
                fire_progress(delta_process, raw_text, max_tokens, True)
                parsed_content = self._parse_content(result)
                return {
                    "content": parsed_content,
                    "usage": result.get("usage", {}),
                }
            else:
                error_msg = f"请求失败: {response.status_code}"
                logger.error(f"❌ Claude API 调用失败 - elapsed={elapsed:.2f}s, status={response.status_code}, error={response.text[:200]}")
                return {"content": None, "error": error_msg, "usage": {}}

        except requests.exceptions.Timeout as e:
            elapsed = (datetime.now() - start_time).total_seconds()
            logger.error(f"❌ Claude API 请求超时 - elapsed={elapsed:.2f}s", exc_info=True)
            return {"content": None, "error": f"请求超时: {str(e)}", "usage": {}}
        except requests.exceptions.ConnectionError as e:
            elapsed = (datetime.now() - start_time).total_seconds()
            logger.error(f"❌ Claude API 连接错误 - elapsed={elapsed:.2f}s, url={url}", exc_info=True)
            return {"content": None, "error": f"连接错误: {str(e)}", "usage": {}}
        except Exception as e:
            elapsed = (datetime.now() - start_time).total_seconds()
            logger.error(f"❌ Claude API 请求异常 - elapsed={elapsed:.2f}s, error={str(e)}", exc_info=True)
            return {"content": None, "error": f"请求异常: {e}", "usage": {}}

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
            "api_type": "claude"
        }

    def cleanup(self):
        """清理资源"""
        self.is_loaded = False


# 全局单例实例
_claude_model_instance: Optional[AEClaudeModel] = None


def get_claude_model(base_url: str = None, auth_token: str = None) -> AEClaudeModel:
    """
    获取 Claude 模型单例实例

    Args:
        base_url: API 基础 URL（仅首次调用时有效）
        auth_token: 认证 token（仅首次调用时有效）

    Returns:
        AEClaudeModel: Claude 模型实例
    """
    global _claude_model_instance
    if _claude_model_instance is None:
        _claude_model_instance = AEClaudeModel(base_url, auth_token)
    return _claude_model_instance


def cleanup_claude_model():
    """清理全局 Claude 模型实例"""
    global _claude_model_instance
    if _claude_model_instance is not None:
        _claude_model_instance.cleanup()
        _claude_model_instance = None


# def call_claude_api_stream(message, system=None, tools=None, level=AEAiLevel.default):

#     # 从配置中读取参数
#     base_url = "http://model.mify.ai.srv/anthropic"
#     auth_token = "sk-psTx7IFlW79l67Or8JqLsBL0CqCtkhVlHoOMfRMts1Ugkdiu"

#     model = "ppio/pa/claude-haiku-4-5-20251001"  # 或使用其他模型
#     if level == AEAiLevel.high:
#         model = "ppio/pa/claude-opus-4-6"
#     elif level == AEAiLevel.middle:
#         model = "ppio/pa/claude-sonnet-4-5-20250929"

#     url = f"{base_url}/v1/messages"
#     headers = {
#         "x-api-key": auth_token,
#         "anthropic-version": "2023-06-01",
#         "content-type": "application/json"
#     }

#     payload = {
#         "model": model,
#         "max_tokens": 4096,
#         "temperature": 0.7,
#         "stream": True,
#         "messages": message
#     }

#     if system:
#         payload["system"] = system

#     if tools:
#         payload["tools"] = tools

#     try:
#         response = requests.post(url, headers=headers, json=payload, stream=True)
    
#         if response.status_code == 200:
#             for line in response.iter_lines():
#                 if line:
#                     line = line.decode('utf-8')
#                     if line.startswith('data: '):
#                         data = line[6:]
#                         if data == '[DONE]':
#                             break
#                         try:
#                             chunk = json.loads(data)

#                             # Claude API 的流式响应格式
#                             if 'delta' in chunk.get('content', [{}])[0]:
#                                 text = chunk['content'][0]['delta'].get('text', '')
#                                 if text:
#                                     yield text  # 逐字返回

#                         except json.JSONDecodeError:
#                             continue
#                     else:
#                         yield f"错误: {response.status_code}"
            
#     except Exception as e:
#         return f"请求异常: {e}"