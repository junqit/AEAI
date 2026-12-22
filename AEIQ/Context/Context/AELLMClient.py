import json
import logging

import httpx
from json_repair import repair_json

from .AELLMPayload import AELLMPayload
from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT

logger = logging.getLogger(__name__)

LLM_SERVICE_URL = "http://127.0.0.1:9999/aellms/question"
LLM_HEADERS = {"AE-API-Key": "ae-agent-2024-fixed-key-9527"}

# AsyncClient 绑定到首次创建它的 loop，跨请求复用连接池
_async_client: httpx.AsyncClient = None


def _get_async_client() -> httpx.AsyncClient:
    global _async_client
    if _async_client is None or _async_client.is_closed:
        _async_client = httpx.AsyncClient(timeout=None, limits=httpx.Limits(max_connections=50))
    return _async_client


async def send_llm_request(payload: AELLMPayload) -> dict:
    """发 LLM 请求，回包解析后回填信封返回（ident 逐字保留）；失败回填失败占位信封避免挂死。"""
    try:
        client = _get_async_client()
        request_dic = payload.to_llm_request_dic()
        logger.info("[LLM] 发送请求:\n%s", json.dumps(request_dic["messages"], ensure_ascii=False, indent=2))
        resp = await client.post(LLM_SERVICE_URL, json=request_dic, headers=LLM_HEADERS)
        result = resp.json()
        reply = result.get("response", "")
        elapsed = result.get("elapsed_seconds")
        logger.info(
            "[LLM] 收到回复: %d chars%s\n%s",
            len(reply) if reply else 0,
            f", 耗时: {elapsed:.2f}s" if isinstance(elapsed, (int, float)) else "",
            reply or "",
        )
        usage = result.get("usage") or {}
        if usage:
            logger.info("[LLM] token: prompt=%s, completion=%s, total=%s",
                        usage.get("prompt_tokens", "-"), usage.get("completion_tokens", "-"), usage.get("total_tokens", "-"))
        filled_content = _parse_content_json(reply)
        return payload.fill_content(filled_content)
    except Exception as e:
        logger.error(f"LLM request failed: {e}")
        return payload.fill_content(None)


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
