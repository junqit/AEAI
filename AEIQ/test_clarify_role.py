"""
clarify_role 行动单元测试

覆盖：
1. 角色信息回包非空：写入 task_role，flow 不完成；为空：以错误完成本 flow。
2. 决策选中 clarify_role：在当前 flow 原地执行，请求携带【当前任务】，输出模板为一段文本。
3. 回包后回到决策循环：clarify_role 标记为已执行，后续请求把 task_role 作为首条 system 消息。
4. flow 不再持有 title / responsibility，也不再提供 role_brief。

运行：python AEIQ/test_clarify_role.py；LLM 请求经 delegate 替身截获，不调用真实 LLM。
"""
import sys
import unittest
from pathlib import Path

# 与 app.py 一致：仓库根目录（common）与 AEIQ 目录加入导入路径
AEIQ_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(AEIQ_DIR.parent))
sys.path.insert(0, str(AEIQ_DIR))

from common.AELLMEnums import AELLMDataType  # noqa: E402
from Context.Context.AELLMPayload import AELLMPayload, llm_placeholder  # noqa: E402
from Roles.AEOrchestrator import AEOrchestrator  # noqa: E402
from WorkFlows.FlowWork.AEFlowInput import AEFlowInput, AEFlowStatus  # noqa: E402
from WorkFlows.FlowWork.AEFlowOutput import AE_OUT_DATA, AEFlowCompleteResult, AEFlowOutput  # noqa: E402

PARENT_TASK = "分析项目的目录结构"
ROLE_INFO = "你的角色是代码仓库分析员，能力范围是读取并梳理目录结构，禁止修改任何文件。"


class RecordingDelegate:
    """delegate 替身：记录发出的 LLM 请求，不调用真实 LLM。"""

    def __init__(self):
        self.requests = []

    def flow_send_request(self, payload):
        self.requests.append(payload)

    def receive_flow_complete(self, flow_output):
        return True


def make_started_flow(content, delegate):
    """创建并启动一个根 flow（已发出 action catalog 请求，调用方按需清空记录）。"""
    flow = AEOrchestrator(
        flowOutput=AEFlowOutput(ident="root", out_schema={AE_OUT_DATA: llm_placeholder(AELLMDataType.string)}),
        ident="root",
        flowInput=AEFlowInput(content=content, ident="root"),
    )
    flow.set_delegate(delegate)
    flow.on_flow_start()
    return flow


def llm_content_template(payload):
    """沿 out_data 链取最内层交给 LLM 填写的模板（跳过 flow 各层包装的路由信封）。"""
    node = payload.out_schema
    while isinstance(node.get(AE_OUT_DATA), dict) and AE_OUT_DATA in node[AE_OUT_DATA]:
        node = node[AE_OUT_DATA]
    return node[AE_OUT_DATA]


class ReceiveRoleInfoTest(unittest.TestCase):
    """角色信息回包（一段文本）：写入 task_role。"""

    def setUp(self):
        # delegate 经 weakref 挂到 flow 上，这里必须持有强引用，否则用例执行中被回收
        self.delegate = RecordingDelegate()
        self.flow = make_started_flow(PARENT_TASK, self.delegate)

    def test_receive_role_info_holds_content_without_completing(self):
        self.assertTrue(self.flow.receiveRoleInfomation(f"  {ROLE_INFO}\n"))
        self.assertEqual(self.flow.task_role, ROLE_INFO)
        self.assertEqual(self.flow.status, AEFlowStatus.processing)
        self.assertEqual(self.flow.output.outResult, "")

    def test_receive_empty_role_info_completes_with_error(self):
        self.assertFalse(self.flow.receiveRoleInfomation("  "))
        self.assertEqual(self.flow.task_role, "")
        self.assertEqual(self.flow.status, AEFlowStatus.complete)
        self.assertEqual(self.flow.output.result, AEFlowCompleteResult.error)
        self.assertIn("llm 未返回", self.flow.output.outResult)


class ClarifyRoleDecisionTest(unittest.TestCase):
    """决策选中 clarify_role：在当前 flow 原地执行，回包后继续决策。"""

    def setUp(self):
        self.delegate = RecordingDelegate()
        self.flow = make_started_flow(PARENT_TASK, self.delegate)
        self.delegate.requests.clear()

    def test_clarify_role_runs_in_place_with_current_task(self):
        self.flow.receive_orchestrate({"action": "clarify_role", "reason": "缺少执行主体"})
        self.assertEqual(self.flow.sub_flow_manager.all_flows(), [])
        self.assertEqual(self.flow.status, AEFlowStatus.processing)
        # 请求携带【当前任务】；输出模板是一段文本，不包 JSON 字段
        self.assertEqual(len(self.delegate.requests), 1)
        payload = self.delegate.requests[0]
        self.assertIn(f"【当前任务】：{PARENT_TASK}", payload.get_target_tasks())
        self.assertEqual(llm_content_template(payload), llm_placeholder(AELLMDataType.string))
        self.assertIn("填写内容", payload.get_user_message())
        self.assertIn("禁止事项", payload.get_user_message())

    def test_role_info_then_returns_to_decision_loop(self):
        self.flow.receive_orchestrate({"action": "clarify_role", "reason": "缺少执行主体"})
        self.assertTrue(self.flow.receiveRoleInfomation(ROLE_INFO))
        self.assertEqual(self.flow.status, AEFlowStatus.processing)
        self.assertEqual(self.flow.task_role, ROLE_INFO)
        # 回到决策循环：重新生成 action catalog，clarify_role 已标记为执行、不再出现在行动列表
        self.assertEqual(len(self.delegate.requests), 2)
        next_payload = self.delegate.requests[1]
        self.assertNotIn("clarify_role", next_payload.get_user_message())
        self.assertEqual(next_payload.llm_messages[0]["content"], ROLE_INFO)

    def test_task_role_is_injected_as_first_system_message(self):
        self.flow.task_role = ROLE_INFO
        payload = AELLMPayload(out_schema={AE_OUT_DATA: llm_placeholder(AELLMDataType.string)}, deepth=self.flow.deepth)
        payload.add_user_message("请求")
        self.flow.flow_send_request(payload)
        messages = self.delegate.requests[0].llm_messages
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[0]["content"], ROLE_INFO)
        self.assertIn(f"【当前任务】：{PARENT_TASK}", self.delegate.requests[0].get_target_tasks())

    def test_flow_has_no_title_or_role_brief(self):
        self.assertFalse(hasattr(self.flow, "title"))
        self.assertFalse(hasattr(self.flow, "responsibility"))
        self.assertFalse(hasattr(self.flow, "role_brief"))
        info = self.flow.flow_complete_info()
        self.assertNotIn("title", info)
        self.assertNotIn("responsibility", info)


if __name__ == "__main__":
    unittest.main(verbosity=2)
