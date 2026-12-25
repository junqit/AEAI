import json
import logging

import httpx

from .AELLMPayload import AELLMPayload

logger = logging.getLogger(__name__)

LLM_SERVICE_URL = "http://127.0.0.1:9999/aellms/question"
LLM_HEADERS = {"AE-API-Key": "ae-agent-2024-fixed-key-9527"}

# 回包不完整时的最大请求次数：缺字段、占位符未替换、回包结构不符合模板、未返回内容
MAX_ATTEMPTS = 3

# AsyncClient 绑定到首次创建它的 loop，跨请求复用连接池
_async_client: httpx.AsyncClient = None


def _get_async_client() -> httpx.AsyncClient:
    global _async_client
    if _async_client is None or _async_client.is_closed:
        _async_client = httpx.AsyncClient(timeout=None, limits=httpx.Limits(max_connections=50))
    return _async_client


async def send_llm_request(payload: AELLMPayload) -> dict:
    """发 LLM 请求，回包校验后回填信封返回（ident 逐字保留）。

    回包不完整时重新请求，最多 MAX_ATTEMPTS 次；仍不完整或请求失败时返回未填充的信封，由上层按 llm 未返回处理。
    """
    envelope = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        filled_content = None
        try:
            client = _get_async_client()
            request_dic = payload.to_llm_request_dic()
            logger.info("[LLM] 发送请求: %s", json.dumps(request_dic, ensure_ascii=False, indent=2))
            resp = await client.post(LLM_SERVICE_URL, json=request_dic, headers=LLM_HEADERS)
            result = resp.json()
            logger.info("[LLM] 接收响应: %s", json.dumps(result, ensure_ascii=False, indent=2))
            filled_content = result.get("result")
        except Exception as e:
            logger.error(f"LLM request failed: {e}")
        envelope, error = payload.fill_content(filled_content)
        if not error:
            return envelope
        logger.warning("[LLM] 回包不完整，第 %d/%d 次请求：%s", attempt, MAX_ATTEMPTS, error)
    return envelope

