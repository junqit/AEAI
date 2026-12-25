import json
import logging

import httpx
from json_repair import repair_json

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
        envelope = payload.fill_content(filled_content)
        if not payload.fill_error:
            return envelope
        logger.warning("[LLM] 回包不完整，第 %d/%d 次请求：%s", attempt, MAX_ATTEMPTS, payload.fill_error)
    return envelope


def _strip_code_fence(text: str) -> str:
    """去掉 LLM 回复可能包裹的 ```json ... ``` 代码块围栏。"""
    t = text.strip()
    if t.startswith("```"):
        lines = t.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines)
    return t


def _parse_content_json(reply: str):
    """解析 LLM 回包为 dict 或 list；非 dict/list 返回 None（LLM 未按 JSON 结构返回）。"""
    if not reply:
        return None
    stripped = _strip_code_fence(reply)
    try:
        parsed = repair_json(stripped, return_objects=True)
    except Exception as e:
        logger.error("内容 JSON 解析失败: %s\nreply(前2000字符)=%s", e, reply[:2000])
        return None
    if not isinstance(parsed, (dict, list)):
        logger.warning("LLM 未按 JSON 结构输出（得到 %s）", type(parsed).__name__)
        return None
    return parsed


async def close_client():
    global _async_client
    if _async_client and not _async_client.is_closed:
        await _async_client.aclose()
        _async_client = None
