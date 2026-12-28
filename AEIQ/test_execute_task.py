"""
execute_task / program_task 行动单元测试

覆盖：
1. 决策选中 execute_task：另起子 flow 执行；子 flow 不直接编写程序，而是先发 Action 决策请求，
   可用行动限定为 串行拆解（serial_decompose）/ 任务程序化（program_task）两类。
2. 子 flow 决策选中 program_task：在当前 flow 原地执行，重置状态后探测环境并请求规划。
3. 子 flow 决策选中 serial_decompose：另起子 flow 执行串行拆解。

运行：python AEIQ/test_execute_task.py；LLM 请求经 delegate 替身截获，不调用真实 LLM；
环境探测（AEScriptSystem）用替身替代，不运行真实命令。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

# 与 app.py 一致：仓库根目录（common）与 AEIQ 目录加入导入路径
AEIQ_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(AEIQ_DIR.parent))
sys.path.insert(0, str(AEIQ_DIR))

from common.AELLMEnums import AELLMDataType  # noqa: E402
from Context.Context.AELLMPayload import llm_placeholder  # noqa: E402
from Roles.AEOrchestrator import AEOrchestrator  # noqa: E402
from Roles.RoleBase.AEAction.AEActionType import AEAction  # noqa: E402
from WorkFlows.FlowWork.AEFlowInput import AEFlowInput, AEFlowStatus  # noqa: E402
from WorkFlows.FlowWork.AEFlowOutput import AE_OUT_DATA, AEFlowOutput  # noqa: E402

PARENT_TASK = "统计当前目录下各类型文件的数量"
CATALOG = {"serial_decompose": "任务可拆成先统计再汇总两步", "program_task": "任务可用一段脚本直接完成"}


class RecordingDelegate:
    """delegate 替身：记录发出的 LLM 请求，不调用真实 LLM。"""

    def __init__(self):
        self.requests = []

    def flow_send_request(self, payload):
        self.requests.append(payload)

    def receive_flow_complete(self, flow_output):
        return True


class FakeScriptSystem:
    """AEScriptSystem 替身：避免构造时真实探测环境（运行解释器 --version 等命令）。"""

    def get_system_info(self):
        return "测试系统信息"

    def get_scripts_info(self):
        return "python3"

    def get_work_dir(self):
        return "/tmp/aeiq-test"


def make_execute_task_subflow(delegate):
    """根 flow 决策 execute_task 后创建并启动的子 flow（born_action = execute_task）；
    清空根 flow 自身的请求记录，返回后记录中只有子 flow 发出的请求。"""
    root = AEOrchestrator(
        flowOutput=AEFlowOutput(ident="root", out_schema={AE_OUT_DATA: llm_placeholder(AELLMDataType.string)}),
        ident="root",
        flowInput=AEFlowInput(content=PARENT_TASK, ident="root"),
    )
    root.set_delegate(delegate)
    root.on_flow_start()
    delegate.requests.clear()
    root.receive_orchestrate({"action": "execute_task", "reason": "任务无法再拆解"})
    return root.sub_flow_manager.all_flows()[0]


def llm_content_template(payload):
    """沿 out_data 链取最内层交给 LLM 填写的模板（跳过 flow 各层包装的路由信封）。"""
    node = payload.out_schema
    while isinstance(node.get(AE_OUT_DATA), dict) and AE_OUT_DATA in node[AE_OUT_DATA]:
        node = node[AE_OUT_DATA]
    return node[AE_OUT_DATA]


class ExecuteTaskSubflowMixin:
    """公共准备：得到已启动的 execute_task 子 flow，请求记录中只有它发出的请求。"""

    def setUp(self):
        # delegate 经 weakref 挂到 flow 上，这里必须持有强引用，否则用例执行中被回收
        self.delegate = RecordingDelegate()
        patcher = patch("Roles.capability.execute.AERoleExecute.AEScriptSystem", FakeScriptSystem)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sub = make_execute_task_subflow(self.delegate)


class ExecuteTaskSubflowTest(ExecuteTaskSubflowMixin, unittest.TestCase):
    """决策选中 execute_task：子 flow 先发 Action 决策请求，可用行动限定为两类。"""

    def test_subflow_requests_action_catalog_for_exactly_two_actions(self):
        self.assertEqual(self.sub.get_born_action().action, AEAction.execute_task)
        self.assertEqual(self.sub._remaining_actions, {AEAction.serial_decompose, AEAction.program_task})
        # 子 flow 启动后先发 action catalog 请求（不直接请求规划），行动列表仅含这两类行动
        self.assertEqual(len(self.delegate.requests), 1)
        catalog_request = self.delegate.requests[0]
        self.assertEqual(set(llm_content_template(catalog_request)), {"serial_decompose", "program_task"})
        self.assertIn("为下列每个行动填写选择条件", catalog_request.get_user_message())
        self.assertIsNone(self.sub._plan)

    def test_decision_request_offers_exactly_the_two_actions(self):
        self.sub.receive_catalog_then_decision(CATALOG)
        self.assertEqual(len(self.delegate.requests), 2)
        decision_request = self.delegate.requests[1]
        self.assertIn("可用行动：serial_decompose、program_task", decision_request.get_user_message())
        self.assertEqual(set(llm_content_template(decision_request)), {"action", "reason"})


class ProgramTaskDecisionTest(ExecuteTaskSubflowMixin, unittest.TestCase):
    """子 flow 决策选中 program_task：在当前 flow 原地执行，重置状态后探测环境并请求规划。"""

    def test_program_task_decision_resets_state_and_requests_plan(self):
        # 预置上一次执行遗留的状态，验证进入 program_task 时被重置
        self.sub._plan = {"steps": "遗留方案", "write": False, "completion": "遗留标准"}
        self.sub._runs = ["遗留脚本"]
        self.sub.receive_catalog_then_decision(CATALOG)
        self.sub.receive_orchestrate({"action": "program_task", "reason": "可直接编写脚本完成"})
        # 在当前 flow 原地执行：不另起子 flow，flow 继续处理中
        self.assertEqual(self.sub.sub_flow_manager.all_flows(), [])
        self.assertEqual(self.sub.status, AEFlowStatus.processing)
        # catalog 请求、决策请求之后是规划请求（探测环境后进入规划）
        self.assertEqual(len(self.delegate.requests), 3)
        plan_request = self.delegate.requests[-1]
        self.assertEqual(set(llm_content_template(plan_request)), {"steps", "write", "completion"})
        self.assertIn("制定完成【当前任务】的方案", plan_request.get_user_message())
        self.assertIsNone(self.sub._plan)
        self.assertEqual(self.sub._runs, [])


class SerialDecomposeDecisionTest(ExecuteTaskSubflowMixin, unittest.TestCase):
    """子 flow 决策选中 serial_decompose：另起子 flow 执行串行拆解。"""

    def test_serial_decompose_decision_creates_subflow(self):
        self.sub.receive_catalog_then_decision(CATALOG)
        self.sub.receive_orchestrate({"action": "serial_decompose", "reason": "任务有先后依赖"})
        nested = self.sub.sub_flow_manager.all_flows()
        self.assertEqual(len(nested), 1)
        self.assertEqual(nested[0].get_born_action().action, AEAction.serial_decompose)


if __name__ == "__main__":
    unittest.main(verbosity=2)
