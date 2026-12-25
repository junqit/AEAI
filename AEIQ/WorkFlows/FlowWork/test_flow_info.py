"""测试 generateFlowOutput：out_data 支持 dict / list / str，其他类型报错。"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "AEIQ")]

from Tools.Excutor.AERuntimeExcutor import AEFunctional  # noqa: E402
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo, AE_IDENT, AE_OUT_DATA, AE_funcationkey  # noqa: E402
from WorkFlows.FlowWork.AEFlowOutput import AEFlowOutput  # noqa: E402


class TestGenerateFlowOutput(unittest.TestCase):

    def setUp(self):
        flow_output = AEFlowOutput(ident="flow-1", out_schema={AE_OUT_DATA: "{{}}"})
        self.flow = AEFlowInfo(flowOutput=flow_output, ident="flow-1")

    def test_out_data_kept_as_is(self):
        for out_data in ({"type": "{{}}"}, [{"target": "{{}}"}], "{{}}"):
            with self.subTest(out_data=out_data):
                schema = self.flow.generateFlowOutput(AEFunctional.receive_orchestrate, out_data)
                self.assertEqual(schema[AE_IDENT], "flow-1")
                self.assertIs(schema[AE_OUT_DATA], out_data)
                self.assertTrue(self.flow.excutor.contains(schema[AE_funcationkey]))

    def test_none_out_data_uses_flow_output_template(self):
        for schema in (
            self.flow.generateFlowOutput(AEFunctional.receive_orchestrate),
            self.flow.generateFlowOutput(AEFunctional.receive_orchestrate, None),
        ):
            with self.subTest(out_data=schema[AE_OUT_DATA]):
                self.assertEqual(schema[AE_OUT_DATA], "{{}}")

    def test_unsupported_out_data_type_raises(self):
        for out_data in (1, 1.5, True, ("target",)):
            with self.subTest(out_data=out_data):
                with self.assertRaises(TypeError):
                    self.flow.generateFlowOutput(AEFunctional.receive_orchestrate, out_data)


if __name__ == "__main__":
    unittest.main()
