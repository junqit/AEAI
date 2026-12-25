"""测试 flow 请求自身输出：直接把 out_schema 里的模板交给 generateFlowOutput；回包按纯文本接收。"""

import os
import sys
import unittest
from types import SimpleNamespace

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "AEIQ")]

from Context.Context.AELLMPayload import LLM_PLACEHOLDER  # noqa: E402
from Roles.RoleBase.AEAction.AEActionAnswer import AEActionAnswer  # noqa: E402
from Roles.RoleBase.AEAction.AEActionComplete import AEActionComplete  # noqa: E402
from Roles.capability.execute.AERoleExecute import AERoleExecute  # noqa: E402
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo  # noqa: E402
from WorkFlows.FlowWork.AEFlowOutput import AE_OUT_DATA, AEFlowCompleteResult, AEFlowOutput  # noqa: E402


class _FlowHarness:
    """最小宿主：按 AEFlowInfo 正常初始化，只把 flow_complete 与 flow_send_request 换成记录结果。"""

    def __init__(self):
        flow_output = AEFlowOutput(ident="flow-1", out_schema={AE_OUT_DATA: LLM_PLACEHOLDER})
        AEFlowInfo.__init__(self, flowOutput=flow_output, ident="flow-1")
        self.title = "测试"
        self.input = SimpleNamespace(get_target=lambda: "当前任务")
        self.completed = []
        self.requests = []

    def flow_complete(self, answer, result=AEFlowCompleteResult.success):
        self.completed.append((answer, result))
        return True

    def flow_send_request(self, payload, **kwargs):
        self.requests.append(payload)


class _AnswerFlow(_FlowHarness, AEActionAnswer):
    pass


class _CompleteFlow(_FlowHarness, AEActionComplete):
    pass


class _SummaryFlow(_FlowHarness, AERoleExecute):
    pass


class TestRequestFlowOutput(unittest.TestCase):

    def test_answer_sends_template_without_extra_layer(self):
        flow = _AnswerFlow()
        self.assertTrue(flow.do_answer())
        self.assertEqual(flow.requests[0].out_schema[AE_OUT_DATA], LLM_PLACEHOLDER)

    def test_summary_sends_template_without_extra_layer(self):
        flow = _SummaryFlow()
        flow._script = SimpleNamespace(get_last_step=lambda: SimpleNamespace(output="程序输出"))
        flow._summarize_step_result()
        self.assertEqual(flow.requests[0].out_schema[AE_OUT_DATA], LLM_PLACEHOLDER)

    def test_complete_sends_template_without_extra_layer(self):
        flow = _CompleteFlow()
        flow.do_complete()
        self.assertEqual(flow.requests[0].out_schema[AE_OUT_DATA], LLM_PLACEHOLDER)


class TestReceiveFlowOutput(unittest.TestCase):

    def test_answer_receives_plain_text(self):
        flow = _AnswerFlow()
        flow.receive_summarize_result("结论文本")
        self.assertEqual(flow.completed, [("结论文本", AEFlowCompleteResult.success)])

    def test_summary_receives_plain_text(self):
        flow = _SummaryFlow()
        flow.receive_summary("执行结论")
        self.assertEqual(flow.completed, [("执行结论", AEFlowCompleteResult.success)])

    def test_complete_receives_plain_text(self):
        flow = _CompleteFlow()
        flow.receive_complete_synthesis("最终结论")
        self.assertEqual(flow.completed, [("最终结论", AEFlowCompleteResult.success)])

    def test_complete_without_text_completes_with_error(self):
        flow = _CompleteFlow()
        flow.receive_complete_synthesis("")
        self.assertEqual(flow.completed, [("生成 '任务结果'，llm 未返回", AEFlowCompleteResult.error)])


if __name__ == "__main__":
    unittest.main()
