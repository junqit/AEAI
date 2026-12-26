"""
测试 DeepSeek 适配器的请求与返回流转，不访问真实接口。

用 AEIQ 实际生成的请求走完整流程：请求交给 AEDeepSeekModel 发送，伪造的网关按 OpenAI 格式流式返回，
回复再交回 AEIQ 回填校验。覆盖三种模板：JSON 结构、列表结构、文本结构，以及接口签名与异常处理。
"""
import importlib
import inspect
import json
import math
import os
import sys
import unittest
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(_ROOT, "llms"), _ROOT, os.path.join(_ROOT, "AEIQ")]

base_provider = importlib.import_module("LLMProviders.AEBaseProvider")  # noqa: E402
from llm.AELLMInterface import AELLMInterface  # noqa: E402
from llm.deepseek import deepseek as ds  # noqa: E402
from common.AELLMEnums import AELLMDataType  # noqa: E402
from Context.Context.AELLMPayload import AELLMPayload, llm_placeholder  # noqa: E402
from WorkFlows.FlowWork.AEFlowKeys import AE_CONSTRAINT, AE_IDENT, AE_TARGET  # noqa: E402
from WorkFlows.FlowWork.AEFlowOutput import AE_OUT_DATA  # noqa: E402

# 回复里特意包含「久」：它的 UTF-8 编码带有 0x85 字节，按错误编码解码时这个字节会被当作换行，导致内容丢失
DICT_REPLY = {
    "target": "获取未来一周的天气预报",
    "constraint": "位置信息须通过脚本获取并验证，不能沿用长久的旧数据",
}
LIST_REPLY = [
    {"target": "获取当前位置", "reason": "天气查询依赖位置，不能沿用长久的旧数据"},
    {"target": "查询未来一周的天气", "reason": "回答【当前任务】所需"},
]
TEXT_REPLY = "未来一周的天气需要先获取位置再查询，不能沿用长久的旧数据。"
TEST_KEY = "test-key"


def _sse(chunk) -> bytes:
    return ("data: " + json.dumps(chunk, ensure_ascii=False)).encode("utf-8")


def _stream_lines(text: str, pieces: int = 4) -> list:
    """把一段完整的回复文本拆成多个 OpenAI 格式的分片：思考内容、回答内容、结束分片、[DONE]。"""
    step = max(1, math.ceil(len(text) / pieces))
    lines = [_sse({"id": "chatcmpl-1", "choices": [{"delta": {"reasoning_content": "先确认回复结构"}, "finish_reason": None}]})]
    lines += [
        _sse({"id": "chatcmpl-1", "choices": [{"delta": {"content": text[i:i + step]}, "finish_reason": None}]})
        for i in range(0, len(text), step)
    ]
    lines.append(_sse({
        "id": "chatcmpl-1",
        "choices": [{"delta": {}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 9},
    }))
    lines.append(b"data: [DONE]")
    return [b""] + lines


class _StreamResponse:
    """流式响应：iter_lines 与 requests 一致，按字节返回每一行。"""

    status_code = 200
    text = ""

    def __init__(self, lines):
        self._lines = lines
        # 网关不声明字符集时 requests 给出的默认编码，适配器须显式改用 UTF-8
        self.encoding = "ISO-8859-1"
        self.closed = False

    def iter_lines(self, *args, **kwargs):
        return iter(self._lines)

    def close(self):
        self.closed = True


class _ErrorResponse:
    def __init__(self, status):
        self.status_code = status
        self.text = '{"error": "upstream error"}'
        self.encoding = None
        self.closed = False

    def iter_lines(self, *args, **kwargs):
        return iter([])

    def close(self):
        self.closed = True


class _FakeGateway:
    """按顺序返回预设响应，并记录每次请求的地址、请求头与请求体。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def post(self, url, headers=None, json=None, timeout=None, stream=False):
        self.requests.append({"url": url, "headers": headers, "payload": json, "stream": stream})
        return self.responses.pop(0)


def _payload(out_data) -> AELLMPayload:
    """按 generateFlowOutput 的信封结构构造请求。"""
    return AELLMPayload(out_schema={AE_IDENT: "flow-1", "excutor": "key-1", AE_OUT_DATA: out_data}, deepth=1)


def _send(payload, gateway, **kwargs):
    """按 llms 服务的调用方式发送请求，返回模型结果、思考进度记录、回答进度记录。"""
    request = payload.to_llm_request_dic()
    thinks, deltas = [], []
    with mock.patch.object(ds.requests, "post", side_effect=gateway.post), mock.patch.object(ds.time, "sleep"):
        result = ds.AEDeepSeekModel().generate(
            request["messages"], auth_key=TEST_KEY, temperature=request["temperature"],
            think_process=thinks.append, delta_process=deltas.append, **kwargs,
        )
    return result, thinks, deltas


class TestRequest(unittest.TestCase):

    def test_request_matches_gateway_api(self):
        gateway = _FakeGateway([_StreamResponse(_stream_lines("{}"))])
        _send(_payload({AE_TARGET: llm_placeholder(AELLMDataType.string)}), gateway)
        sent = gateway.requests[0]
        self.assertEqual(sent["url"], "https://api.llm.mioffice.cn/v1/chat/completions")
        self.assertEqual(sent["headers"], {
            "Authorization": f"Bearer {TEST_KEY}",
            "X-Model-Provider-Id": "ppio",
            "Content-Type": "application/json",
        })
        self.assertEqual(set(sent["payload"]), {"model", "messages", "temperature", "stream"})
        self.assertEqual(sent["payload"]["model"], "deepseek-v4.1-flash")
        self.assertTrue(sent["payload"]["stream"])
        self.assertTrue(sent["stream"])

    def test_system_messages_are_merged_into_first_message(self):
        payload = _payload({AE_TARGET: llm_placeholder(AELLMDataType.string)})
        payload.add_system_message("规则一")
        payload.add_system_message("规则二")
        payload.add_user_message("任务")
        gateway = _FakeGateway([_StreamResponse(_stream_lines("{}"))])
        _send(payload, gateway)
        messages = gateway.requests[0]["payload"]["messages"]
        roles = [message["role"] for message in messages]
        self.assertEqual(roles[0], "system")
        self.assertEqual(roles.count("system"), 1)
        self.assertEqual(roles[-1], "user")
        self.assertIn("规则一", messages[0]["content"])
        self.assertIn("规则二", messages[0]["content"])


class TestRoundTrip(unittest.TestCase):

    def _check_stream_progress(self, thinks, deltas, reply_text):
        # 思考内容逐段上报；回答内容逐段上报，并以完整回复收尾
        self.assertGreaterEqual(len(thinks), 1)
        self.assertGreater(len(deltas), 1)
        self.assertFalse(any(item["final"] for item in deltas[:-1]))
        self.assertTrue(deltas[-1]["final"])
        self.assertEqual(deltas[-1]["content"], reply_text)

    def test_dict_template(self):
        reply = json.dumps(DICT_REPLY, ensure_ascii=False)
        payload = _payload({AE_TARGET: llm_placeholder(AELLMDataType.string), AE_CONSTRAINT: llm_placeholder(AELLMDataType.string)})
        gateway = _FakeGateway([_StreamResponse(_stream_lines(reply))])
        result, thinks, deltas = _send(payload, gateway)
        self.assertEqual(result["result"], DICT_REPLY)
        self.assertEqual(result["usage"], {"prompt_tokens": 7, "completion_tokens": 9})
        self._check_stream_progress(thinks, deltas, reply)
        envelope, error = payload.fill_content(result["result"])
        self.assertEqual(error, "")
        self.assertEqual(envelope[AE_OUT_DATA], DICT_REPLY)

    def test_list_template(self):
        reply = json.dumps(LIST_REPLY, ensure_ascii=False)
        payload = _payload([{"target": llm_placeholder(AELLMDataType.string), "reason": llm_placeholder(AELLMDataType.string)}])
        gateway = _FakeGateway([_StreamResponse(_stream_lines(reply))])
        result, thinks, deltas = _send(payload, gateway)
        self.assertEqual(result["result"], LIST_REPLY)
        self._check_stream_progress(thinks, deltas, reply)
        envelope, error = payload.fill_content(result["result"])
        self.assertEqual(error, "")
        self.assertEqual(envelope[AE_OUT_DATA], LIST_REPLY)

    def test_text_template(self):
        payload = _payload(llm_placeholder(AELLMDataType.string))
        gateway = _FakeGateway([_StreamResponse(_stream_lines(TEXT_REPLY))])
        result, thinks, deltas = _send(payload, gateway)
        self.assertEqual(result["result"], TEXT_REPLY)
        self._check_stream_progress(thinks, deltas, TEXT_REPLY)
        envelope, error = payload.fill_content(result["result"])
        self.assertEqual(error, "")
        self.assertEqual(envelope[AE_OUT_DATA], TEXT_REPLY)


class TestFailures(unittest.TestCase):

    def test_truncated_stream_is_retried_then_fails(self):
        # 既没有结束分片也没有 [DONE]，视为流被中途截断
        lines = [line for line in _stream_lines("{}") if b'"finish_reason": "stop"' not in line][:-1]
        gateway = _FakeGateway([_StreamResponse(lines)] * 10)
        result, _, _ = _send(_payload({AE_TARGET: llm_placeholder(AELLMDataType.string)}), gateway)
        self.assertIsNone(result["result"])
        self.assertIn("重试 10 次", result["error"])
        self.assertEqual(len(gateway.requests), 10)

    def test_client_error_is_not_retried(self):
        gateway = _FakeGateway([_ErrorResponse(401)])
        result, _, _ = _send(_payload({AE_TARGET: llm_placeholder(AELLMDataType.string)}), gateway)
        self.assertIsNone(result["result"])
        self.assertIn("不可重试", result["error"])
        self.assertEqual(len(gateway.requests), 1)

    def test_server_error_is_retried(self):
        reply = json.dumps(DICT_REPLY, ensure_ascii=False)
        gateway = _FakeGateway([_ErrorResponse(503), _StreamResponse(_stream_lines(reply))])
        result, _, _ = _send(_payload({AE_TARGET: llm_placeholder(AELLMDataType.string), AE_CONSTRAINT: llm_placeholder(AELLMDataType.string)}), gateway)
        self.assertEqual(result["result"], DICT_REPLY)
        self.assertEqual(len(gateway.requests), 2)


class TestInterface(unittest.TestCase):

    def test_model_implements_the_shared_interface(self):
        self.assertTrue(issubclass(ds.AEDeepSeekModel, AELLMInterface))
        self.assertEqual(inspect.signature(ds.AEDeepSeekModel.generate), inspect.signature(AELLMInterface.generate))

    def test_max_tokens_is_optional(self):
        reply = json.dumps(DICT_REPLY, ensure_ascii=False)
        gateway = _FakeGateway([_StreamResponse(_stream_lines(reply))])
        payload = _payload({AE_TARGET: llm_placeholder(AELLMDataType.string), AE_CONSTRAINT: llm_placeholder(AELLMDataType.string)})
        with mock.patch.object(ds.requests, "post", side_effect=gateway.post):
            result = ds.AEDeepSeekModel().generate(payload.to_llm_request_dic()["messages"], auth_key=TEST_KEY, max_tokens=100)
        self.assertEqual(result["result"], DICT_REPLY)
        self.assertEqual(gateway.requests[0]["payload"]["model"], "deepseek-v4.1-flash")


class TestKeys(unittest.TestCase):
    """密钥不写在代码里，由 provider 从密钥文件读取后传给模型。"""

    def test_generate_requires_key(self):
        messages = [{"role": "user", "content": "你好"}]
        with self.assertRaises(TypeError):
            ds.AEDeepSeekModel().generate(messages)
        with self.assertRaises(ValueError):
            ds.AEDeepSeekModel().generate(messages, auth_key="")

    def test_provider_loads_keys_from_file(self):
        import json
        import tempfile
        from LLMProviders.AEBaseProvider import load_llm_key

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "AELLMKeys.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"deepseek": "file-key"}, f)
            with mock.patch.object(base_provider, "LLM_KEYS_FILE", path), mock.patch.object(base_provider, "_llm_keys_cache", None):
                self.assertEqual(load_llm_key("deepseek"), "file-key")
                self.assertEqual(load_llm_key("gemini"), "")
            with mock.patch.object(base_provider, "LLM_KEYS_FILE", os.path.join(folder, "missing.json")), \
                    mock.patch.object(base_provider, "_llm_keys_cache", None):
                with self.assertRaises(FileNotFoundError):
                    load_llm_key("deepseek")


if __name__ == "__main__":
    unittest.main()
