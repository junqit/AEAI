"""测试 AELLMPayload：instruction 组装区分 JSON / String，fill_content 支持 string 模板。"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "AEIQ")]

from Context.Context.AELLMPayload import AELLMPayload, LLM_PLACEHOLDER  # noqa: E402
from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE  # noqa: E402
from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT, AE_IDENT  # noqa: E402
from WorkFlows.FlowWork.AEFlowOutput import AE_OUT_DATA  # noqa: E402


def _instruction(payload: AELLMPayload) -> str:
    """取 instruction：最后一条 system 消息。"""
    messages = payload.to_llm_request_dic()["messages"]
    systems = [m[AE_CONTENT] for m in messages if m[AE_ROLE] == AEConentRole.SYSTEM.value]
    return systems[-1]


def _payload(out_data) -> AELLMPayload:
    """按 generateFlowOutput 的信封结构构造 payload。"""
    return AELLMPayload(out_schema={AE_IDENT: "flow-1", "excutor": "key-1", AE_OUT_DATA: out_data}, deepth=1)


class TestInstruction(unittest.TestCase):

    def test_dict_template_uses_json_instruction(self):
        instruction = _instruction(_payload({"type": LLM_PLACEHOLDER}))
        self.assertTrue(instruction.startswith("必须以下面的完整 JSON 结构返回"))
        self.assertIn(f'1. "{LLM_PLACEHOLDER}" 表示该字段的值待填写。按用户消息中对该字段的说明填写，值的内容和类型都以说明为准；', instruction)
        self.assertIn(f'"type": "{LLM_PLACEHOLDER}"', instruction)

    def test_list_template_uses_json_instruction(self):
        instruction = _instruction(_payload([{"target": LLM_PLACEHOLDER}]))
        self.assertTrue(instruction.startswith("必须以下面的完整 JSON 结构返回"))
        self.assertIn(f'1. "{LLM_PLACEHOLDER}" 表示该字段的值待填写。按用户消息中对该字段的说明填写，值的内容和类型都以说明为准；', instruction)
        self.assertIn(f'"target": "{LLM_PLACEHOLDER}"', instruction)

    def test_str_template_uses_text_instruction(self):
        instruction = _instruction(_payload(LLM_PLACEHOLDER))
        self.assertEqual(
            instruction,
            f"必须按下面的结构返回。{LLM_PLACEHOLDER} 表示待填写的内容，按用户消息中的说明填写，不得输出其他内容。\n\n结构：\n{LLM_PLACEHOLDER}",
        )
        self.assertNotIn("JSON", instruction)

    def test_wrapped_str_template_reaches_innermost(self):
        # flow 发送时会在信封外再包一层 {ident, out_data}
        inner = {AE_IDENT: "flow-1", "excutor": "key-1", AE_OUT_DATA: LLM_PLACEHOLDER}
        payload = AELLMPayload(out_schema={AE_IDENT: "flow-1", AE_OUT_DATA: inner}, deepth=1)
        self.assertIn(f"{LLM_PLACEHOLDER} 表示待填写的内容", _instruction(payload))


class TestFillContent(unittest.TestCase):

    def test_dict_template_filled(self):
        reply = {"type": "python", "reason": "快"}
        filled = _payload({"type": LLM_PLACEHOLDER, "reason": LLM_PLACEHOLDER}).fill_content(reply)
        self.assertEqual(filled[AE_OUT_DATA], reply)

    def test_nested_template_filled(self):
        template = {"result": {"score": LLM_PLACEHOLDER}, "tags": [LLM_PLACEHOLDER]}
        reply = {"result": {"score": 90}, "tags": ["a", "b"]}
        self.assertEqual(_payload(template).fill_content(reply)[AE_OUT_DATA], reply)

    def test_list_template_filled(self):
        reply = [{"target": "a"}, {"target": "b"}]
        self.assertEqual(_payload([{"target": LLM_PLACEHOLDER}]).fill_content(reply)[AE_OUT_DATA], reply)

    def test_str_template_filled_with_text(self):
        self.assertEqual(_payload(LLM_PLACEHOLDER).fill_content("结论文本")[AE_OUT_DATA], "结论文本")

    def test_str_template_filled_with_scalar(self):
        # LLM 服务会把形如数字的纯文本解析成数字
        self.assertEqual(_payload(LLM_PLACEHOLDER).fill_content(42)[AE_OUT_DATA], "42")

    def test_str_template_with_non_text_reply(self):
        for reply in ({"content": "x"}, ["x"], None):
            with self.subTest(reply=reply):
                self.assertEqual(_payload(LLM_PLACEHOLDER).fill_content(reply)[AE_OUT_DATA], "")

    def test_str_template_with_unreplaced_placeholder(self):
        self.assertEqual(_payload(LLM_PLACEHOLDER).fill_content(LLM_PLACEHOLDER)[AE_OUT_DATA], "")

    def test_dict_template_with_unreplaced_placeholder(self):
        reply = {"type": "python", "reason": LLM_PLACEHOLDER}
        template = {"type": LLM_PLACEHOLDER, "reason": LLM_PLACEHOLDER}
        self.assertEqual(_payload(template).fill_content(reply)[AE_OUT_DATA], {})

    def test_nested_unreplaced_placeholder(self):
        template = {"result": {"score": LLM_PLACEHOLDER}}
        self.assertEqual(_payload(template).fill_content({"result": {"score": LLM_PLACEHOLDER}})[AE_OUT_DATA], {})

    def test_list_template_with_unreplaced_placeholder(self):
        reply = [{"target": "a"}, {"target": LLM_PLACEHOLDER}]
        self.assertEqual(_payload([{"target": LLM_PLACEHOLDER}]).fill_content(reply)[AE_OUT_DATA], [])

    def test_dict_template_with_text_reply(self):
        self.assertEqual(_payload({"type": LLM_PLACEHOLDER}).fill_content("纯文本")[AE_OUT_DATA], {})

    def test_flow_output_template_sends_directly(self):
        # flow 请求自身输出时直接传模板：信封的 out_data 里就是模板，经 flow_send_request 外层包装后走文本结构指令
        envelope = {AE_IDENT: "flow-1", "excutor": "key-1", AE_OUT_DATA: LLM_PLACEHOLDER}
        payload = AELLMPayload(out_schema={AE_IDENT: "flow-1", AE_OUT_DATA: envelope}, deepth=1)
        self.assertIn(f"{LLM_PLACEHOLDER} 表示待填写的内容", _instruction(payload))
        filled = payload.fill_content("结论文本")
        self.assertEqual(filled[AE_OUT_DATA][AE_OUT_DATA], "结论文本")


if __name__ == "__main__":
    unittest.main()
