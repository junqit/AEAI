# out_data 占位符统一为 {{LLM填写}}，支持 map / list / string Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** LLM 输出模板的占位符统一为 `{{LLM填写}}`，值的含义只在 User 信息里说明；`out_data` 支持 dict / list / str 三种形态，组装 instruction 时区分 JSON 与 String，`fill_content` 支持 string 模板。

**Architecture:** `AELLMPayload` 提供常量 `LLM_PLACEHOLDER`，`to_llm_request_dic` 按最内层 `out_data` 的类型选择 JSON 结构指令或文本结构指令，`fill_content` 为 string 模板增加回填分支。`AEFlowInfo.generateFlowOutput` 只做类型检查和包装。调用方把 `llm_generate(...)` 换成 `LLM_PLACEHOLDER`，action catalog 的 User 信息补上每个行动的含义，最后删除旧的占位符函数。

**Tech Stack:** Python 3.12，无依赖变更；测试用标准库 `unittest`。

**Spec:** `docs/superpowers/specs/2026-12-25-out-data-placeholder-design.md`

## Global Constraints

- 占位符常量：`LLM_PLACEHOLDER = "{{LLM填写}}"`，定义在 `AEIQ/Context/Context/AELLMPayload.py`。
- `generateFlowOutput(functional, out_data=None)`：`out_data` 接受 dict / list / str / None；None 视为 `{}`；其他类型抛 `TypeError`；不改 `out_data` 的内容。
- string 形态：调用时 `out_data` 传 `LLM_PLACEHOLDER`，str 原样作为模板发给 LLM。现有调用不迁到 string 形态。
- JSON 结构指令（dict / list 模板）逐字如下，`<模板的 JSON>` 为 `json.dumps(template, ensure_ascii=False, indent=2)`：

```
必须以下面的完整 JSON 结构返回。
规则：
1. "{{LLM填写}}" 只出现在值的位置，表示该值待填写；按用户消息对该字段的说明填写。
2. 所有 "{{LLM填写}}" 都必须替换为实际内容，不得保留、不得留空、不得用 null 替代。
3. 键名必须逐字符保留，不增删、改名或改大小写。
4. 不得在 JSON 之外输出任何解释、分析或前缀文字。
5. 如果无法确定某个字段的内容，也必须输出该字段，值写“无法确定”，不得跳过。
6. 数组含单个模板元素时，可生成多个同结构元素。

JSON 结构：
<模板的 JSON>
```

- 文本结构指令（str 模板）逐字如下，`<模板>` 为 str 模板本身：

```
必须按下面的结构返回。{{LLM填写}} 表示待填写的内容，按用户消息中的说明填写，不得输出其他内容。

结构：
<模板>
```

- string 模板回填：str 原样写入；数字、布尔等标量转成字符串；dict、list、None 写入空字符串并打印 warning。
- 占位符校验：回填结果里只要有值仍为 `{{LLM填写}}`，就视为未填充。dict 模板写入 `{}`，list 模板写入 `[]`，string 模板写入空字符串，并打印 warning。
- 不改 `_match_and_extract`、不改 flow 回包路由、不改 llms 服务、不把现有 dict 形态调用改成 string 形态。
- 本计划不包含提交步骤，是否提交由你决定。
- 解释器用 `/Users/tianjunqi/MiniConda/bin/python`（3.12.7，装有项目依赖）。测试文件用 `python <文件>` 直接运行，文件内把仓库根目录和 `AEIQ/` 加入 `sys.path`。
- 代码风格与所在文件一致，改动后运行 `ruff check --no-cache <文件>`。

## Review Focus

1. **双层包装下的 string 模板**：flow 发送时会在 `generateFlowOutput` 的信封外再包一层 `{ident, out_data}`，最内层的 string 模板必须能被取到并走文本结构指令。测试在 Task 2。
2. **嵌套 dict / list 模板**：模板里既有子 dict 又有 list 时，回填结果与 LLM 回复一致。测试在 Task 3。
3. **dict 模板收到纯文本回复**：LLM 没按 JSON 返回时写入 `{}`，不抛异常。测试在 Task 3。
4. **bool、tuple、float 类型的 `out_data`**：`bool` 不是 dict / list / str，必须和其他非法类型一样抛 `TypeError`，不能被放行。测试在 Task 1。
5. **string 模板回复被解析成数字**：LLM 服务会把形如数字的纯文本解析成数字，回填结果应为字符串 `"42"`。测试在 Task 3。
6. **LLM 没有替换占位符**：回包里有值仍是 `{{LLM填写}}` 时不能当作正常值，包括嵌套深处和 list 元素里的值，一律按未填充处理。测试在 Task 3。

---

### Task 1: `generateFlowOutput` 支持 dict / list / str

**Files:**
- Create: `AEIQ/WorkFlows/FlowWork/test_flow_info.py`
- Modify: `AEIQ/WorkFlows/FlowWork/AEFlowInfo.py:78-87`

**Interfaces:**
- Produces: `AEFlowInfo.generateFlowOutput(self, functional: AEFunctional, out_data: Optional[Union[dict, list, str]] = None) -> dict`，返回 `{AE_IDENT, AE_funcationkey, AE_OUT_DATA}`。

- [ ] **Step 1: 写失败的测试**

创建 `AEIQ/WorkFlows/FlowWork/test_flow_info.py`：

```python
"""测试 generateFlowOutput：out_data 支持 dict / list / str，其他类型报错。"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "AEIQ")]

from Tools.Excutor.AERuntimeExcutor import AEFunctional
from WorkFlows.FlowWork.AEFlowInfo import AEFlowInfo, AE_IDENT, AE_OUT_DATA, AE_funcationkey
from WorkFlows.FlowWork.AEFlowOutput import AEFlowOutput


class TestGenerateFlowOutput(unittest.TestCase):

    def setUp(self):
        self.flow = AEFlowInfo(flowOutput=AEFlowOutput(ident="flow-1"), ident="flow-1")

    def test_out_data_kept_as_is(self):
        for out_data in ({"type": "{{LLM填写}}"}, [{"target": "{{LLM填写}}"}], "{{LLM填写}}"):
            with self.subTest(out_data=out_data):
                schema = self.flow.generateFlowOutput(AEFunctional.receive_orchestrate, out_data)
                self.assertEqual(schema[AE_IDENT], "flow-1")
                self.assertIs(schema[AE_OUT_DATA], out_data)
                self.assertTrue(self.flow.excutor.contains(schema[AE_funcationkey]))

    def test_none_out_data_becomes_empty_dict(self):
        schema = self.flow.generateFlowOutput(AEFunctional.receive_orchestrate)
        self.assertEqual(schema[AE_OUT_DATA], {})

    def test_unsupported_out_data_type_raises(self):
        for out_data in (1, 1.5, True, ("target",)):
            with self.subTest(out_data=out_data):
                with self.assertRaises(TypeError):
                    self.flow.generateFlowOutput(AEFunctional.receive_orchestrate, out_data)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/WorkFlows/FlowWork/test_flow_info.py`
Expected: `test_unsupported_out_data_type_raises` FAIL（`TypeError` not raised），其余两个通过。

- [ ] **Step 3: 实现 `generateFlowOutput` 的类型检查**

在 `AEIQ/WorkFlows/FlowWork/AEFlowInfo.py` 中：`typing` 的导入改为 `from typing import Optional, Union`；签名改为 Interfaces 中的签名；方法开头对 `out_data` 做判断，None 换成 `{}`，不是 dict / list / str 的抛 `TypeError`，错误信息写明实际类型；注释同步说明 `out_data` 的三种形态和占位符约定。返回结构不变。

- [ ] **Step 4: 运行测试，确认通过**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/WorkFlows/FlowWork/test_flow_info.py`
Expected: `OK`（3 个测试）。

- [ ] **Step 5: 静态检查**

Run: `ruff check --no-cache AEIQ/WorkFlows/FlowWork/AEFlowInfo.py AEIQ/WorkFlows/FlowWork/test_flow_info.py`
Expected: `All checks passed!`

---

### Task 2: 占位符常量与 instruction 组装区分 JSON / String

**Files:**
- Create: `AEIQ/Context/Context/test_llm_payload.py`
- Modify: `AEIQ/Context/Context/AELLMPayload.py:15-27`（新增常量）、`:79-90`（`_deepest_out_data_node`）、`:123-133`（`to_llm_request_dic`）

**Interfaces:**
- Produces: `LLM_PLACEHOLDER = "{{LLM填写}}"`（模块级常量）。
- Produces: `AELLMPayload.to_llm_request_dic(self) -> dict`，instruction 取 Global Constraints 中两种文案之一。

- [ ] **Step 1: 写失败的测试**

创建 `AEIQ/Context/Context/test_llm_payload.py`，先只写 instruction 部分：

```python
"""测试 AELLMPayload：instruction 组装区分 JSON / String，fill_content 支持 string 模板。"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "AEIQ")]

from Context.Context.AELLMPayload import AELLMPayload, LLM_PLACEHOLDER
from Roles.RoleBase.AERoleType import AEConentRole, AE_ROLE
from WorkFlows.FlowWork.AEFlowInfo import AE_CONTENT, AE_IDENT
from WorkFlows.FlowWork.AEFlowOutput import AE_OUT_DATA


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
        self.assertIn('1. 将 "{{LLM填写}}" 整体替换为实际值；', instruction)
        self.assertIn('"type": "{{LLM填写}}"', instruction)

    def test_list_template_uses_json_instruction(self):
        instruction = _instruction(_payload([{"target": LLM_PLACEHOLDER}]))
        self.assertTrue(instruction.startswith("必须以下面的完整 JSON 结构返回"))
        self.assertIn('"target": "{{LLM填写}}"', instruction)

    def test_str_template_uses_text_instruction(self):
        instruction = _instruction(_payload(LLM_PLACEHOLDER))
        self.assertEqual(
            instruction,
            "必须按下面的结构返回，将 {{LLM填写}} 整体替换为实际内容，不得输出其他内容。\n\n结构：\n{{LLM填写}}",
        )
        self.assertNotIn("JSON", instruction)

    def test_wrapped_str_template_reaches_innermost(self):
        # flow 发送时会在信封外再包一层 {ident, out_data}
        inner = {AE_IDENT: "flow-1", "excutor": "key-1", AE_OUT_DATA: LLM_PLACEHOLDER}
        payload = AELLMPayload(out_schema={AE_IDENT: "flow-1", AE_OUT_DATA: inner}, deepth=1)
        self.assertIn("将 {{LLM填写}} 整体替换为实际内容", _instruction(payload))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 加入常量，让测试可以导入**

在 `AEIQ/Context/Context/AELLMPayload.py` 的 `llm_generate` 定义上方加入 `LLM_PLACEHOLDER = "{{LLM填写}}"` 及一行注释。此步骤保留 `llm_generate`，调用方仍可运行。

- [ ] **Step 3: 运行测试，确认失败**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/Context/Context/test_llm_payload.py`
Expected: 4 个测试全部 FAIL。前两个失败在规则 1 的文案仍是旧的 `<|描述|>` 写法，后两个失败在 string 模板仍走 JSON 结构指令。

- [ ] **Step 4: 实现按类型组装 instruction**

在 `AELLMPayload.py` 中：
- `_deepest_out_data_node` 的返回条件把 str 加入可用的模板类型，其余类型仍返回 `{}`。
- `to_llm_request_dic` 取到最内层模板后分支：str 用文本结构指令，dict / list 用 JSON 结构指令。两种文案逐字按 Global Constraints。

- [ ] **Step 5: 运行测试，确认通过**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/Context/Context/test_llm_payload.py`
Expected: `OK`（4 个测试）。

---

### Task 3: `fill_content` 支持 string 模板

**Files:**
- Modify: `AEIQ/Context/Context/test_llm_payload.py`（追加测试类）
- Modify: `AEIQ/Context/Context/AELLMPayload.py`（`fill_content` 的最后一个分支）

**Interfaces:**
- Consumes: Task 2 的 `_deepest_out_data_node` 返回 str 模板。
- Produces: `AELLMPayload.fill_content(self, filled_content) -> dict`，string 模板的回填规则和占位符校验规则见 Global Constraints。
- Produces: `is_llm_placeholder(value: Any) -> bool`，值为 `LLM_PLACEHOLDER` 时返回 True。
- Produces: `has_llm_placeholder(value: Any) -> bool`，递归判断 dict 或 list 中是否有值仍为 `LLM_PLACEHOLDER`，非容器值直接用 `is_llm_placeholder` 判断。

- [ ] **Step 1: 写失败的测试**

在 `test_llm_payload.py` 的 `if __name__` 之前追加：

```python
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
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/Context/Context/test_llm_payload.py`
Expected: 7 个测试 FAIL，分别是 3 个 `test_str_template_*` 回填测试（实际得到 `{}`）和 4 个占位符未替换的测试（未替换的 `{{LLM填写}}` 被当成正常值写入）；其余 4 个通过。

- [ ] **Step 3: 实现 string 模板的回填和占位符校验**

在 `AELLMPayload.py` 中：
- 新增模块级函数 `has_llm_placeholder`，按 Interfaces 的定义实现。
- `is_llm_placeholder` 改为按 Interfaces 的定义实现。
- `fill_content` 在现有 list 分支之后、最后的 else 之前增加 str 分支：回复为 `LLM_PLACEHOLDER` 时写入空字符串，其余按 Global Constraints 的 string 回填规则写入。
- `fill_content` 的 dict 分支和 list 分支：匹配成功后，结果里仍有 `LLM_PLACEHOLDER` 时分别写入 `{}` 和 `[]`，并打印 warning。warning 文案写明「占位符未被替换」。

- [ ] **Step 4: 运行测试，确认通过**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/Context/Context/test_llm_payload.py`
Expected: `OK`（15 个测试）。

- [ ] **Step 5: 静态检查**

Run: `ruff check --no-cache AEIQ/Context/Context/AELLMPayload.py AEIQ/Context/Context/test_llm_payload.py`
Expected: `All checks passed!`

---

### Task 4: 调用方迁移、action catalog 含义、清理旧占位符函数

**Files:**
- Modify: `AEIQ/Context/Context/AELLMPayload.py:15-27`（删除 `llm_generate`、`LLM_PLACEHOLDER_RE`、`import re`）
- Modify: `AEIQ/Context/Context/AEBaseContext.py:76-80`
- Modify: `AEIQ/Roles/AEOrchestrator.py:18,104-105,203`
- Modify: `AEIQ/Roles/capability/execute/AERoleExecute.py:70-75,139-143,199-203`
- Modify: `AEIQ/Roles/capability/verify/AERoleVerify.py:9`（仅 import）
- Modify: `AEIQ/Roles/RoleBase/Capability/AETargetCapability.py:11,24-25`
- Modify: `AEIQ/Roles/RoleBase/Capability/AEParallelCapability.py:9,23-24`
- Modify: `AEIQ/Roles/RoleBase/Capability/AESerialCapability.py:9,23-24`
- Modify: `AEIQ/Roles/RoleBase/AEAction/AEActionClarify.py:6,32-33`
- Modify: `AEIQ/Roles/RoleBase/AEAction/AEActionCatalog.py:9,64,67-70`
- Modify: `AEIQ/Roles/RoleBase/AEAction/AEActionComplete.py:10,35`
- Modify: `AEIQ/Roles/RoleBase/AEAction/AEActionOptimize.py:9,35-36`

**Interfaces:**
- Consumes: Task 2 的 `LLM_PLACEHOLDER`。
- Produces: 仓库内不再有 `llm_generate`、`LLM_PLACEHOLDER_RE`。

本任务改的是各调用处的模板值和一段 User 信息，不新增单元测试：断言文案的测试只会在改措辞时失败。验证靠已有测试、静态检查、残留检查和导入检查。

- [ ] **Step 1: 替换所有调用处**

逐个文件把 `llm_generate(...)` 换成 `LLM_PLACEHOLDER`，import 同步改为导入 `LLM_PLACEHOLDER`；没有使用的 import 直接删除（`AERoleVerify.py`、`AEActionAnswer.py` 不需要导入）。`AEActionAnswer.py:28` 与 `AERoleExecute.py:241` 透传 `self.output.out_schema`，不用改。

- [ ] **Step 2: action catalog 的 User 信息补上每个行动的含义**

`AEActionCatalog.request_action_catalog` 中：模板改为 `{a.value: LLM_PLACEHOLDER for a in actions}`；User 信息逐字如下，`<含义列表>` 为每个行动一行 `- <行动名>：<ACTION_DESCRIPTIONS 中该行动的描述>`，按 `actions` 顺序换行拼接：

```
围绕【当前任务】，为下列每个行动填写适用条件与禁止事项，各行动独立描述，不相互引用。
字段含义：
<含义列表>
```

- [ ] **Step 3: 删除旧的占位符函数**

在 `AELLMPayload.py` 中删除 `llm_generate`、`LLM_PLACEHOLDER_RE` 和不再使用的 `import re`，保留 Task 3 改好的 `is_llm_placeholder`。`LLM_PLACEHOLDER` 的注释改为说明：`out_data` 中每个值的位置只放该占位符，值的含义在 User 信息中说明。

- [ ] **Step 4: 运行全部测试**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/WorkFlows/FlowWork/test_flow_info.py && /Users/tianjunqi/MiniConda/bin/python AEIQ/Context/Context/test_llm_payload.py`
Expected: 两处均为 `OK`。

- [ ] **Step 5: 残留检查**

Run: `grep -rn --include='*.py' -e 'llm_generate' -e 'LLM_PLACEHOLDER_RE' -e '<|描述|>' AEIQ`
Expected: 无输出。

- [ ] **Step 6: 导入检查**

在仓库根目录运行：

```bash
/Users/tianjunqi/MiniConda/bin/python -B -c "
import importlib, sys
sys.path[:0] = ['AEIQ', '.']
for name in ['Context.Context.AEBaseContext', 'Roles.AEOrchestrator', 'Roles.capability.execute.AERoleExecute',
             'Roles.capability.verify.AERoleVerify', 'Roles.RoleBase.Capability.AETargetCapability',
             'Roles.RoleBase.Capability.AEParallelCapability', 'Roles.RoleBase.Capability.AESerialCapability',
             'Roles.RoleBase.AEAction.AEActionClarify', 'Roles.RoleBase.AEAction.AEActionCatalog',
             'Roles.RoleBase.AEAction.AEActionComplete', 'Roles.RoleBase.AEAction.AEActionOptimize',
             'Roles.RoleBase.AEAction.AEActionAnswer']:
    importlib.import_module(name)
print('import OK')
"
```

Expected: 输出 `import OK`。

- [ ] **Step 7: 静态检查**

Run: `ruff check --no-cache AEIQ/Context/Context/AELLMPayload.py AEIQ/Context/Context/AEBaseContext.py AEIQ/Roles`
Expected: `All checks passed!`

---

### Task 5: flow 自身输出改用 AE_OUT_DATA

**Files:**
- Create: `AEIQ/Roles/test_flow_output_receive.py`
- Modify: `AEIQ/Context/Context/AEBaseContext.py:13,80`
- Modify: `AEIQ/Roles/AEOrchestrator.py:15,203`
- Modify: `AEIQ/Roles/RoleBase/AEAction/AEActionAnswer.py:11,34,42`
- Modify: `AEIQ/Roles/RoleBase/AEAction/AEActionComplete.py:9,13,34-36,41,46,55`
- Modify: `AEIQ/Roles/capability/execute/AERoleExecute.py:11-12,244,255`
- Modify: `AEIQ/Context/Context/test_llm_payload.py`（追加一个结构测试）

**Interfaces:**
- Consumes: Task 2 的 string 模板指令、Task 3 的 string 模板回填。
- Produces: `receive_summarize_result(data)`、`receive_summary(data)`、`receive_complete_synthesis(data)` 从 `data[AE_OUT_DATA]` 读取文本；`data` 为纯文本时行为不变。

- [ ] **Step 1: 写失败的测试**

创建 `AEIQ/Roles/test_flow_output_receive.py`，用只替换了 `flow_complete` 的最小宿主类混入三个接收方法所在的 mixin，断言：

- `receive_summarize_result({AE_OUT_DATA: "结论文本"})` 完成时传入 `"结论文本"`，结果为 success。
- `receive_summarize_result("结论文本")` 行为不变。
- `receive_summary({AE_OUT_DATA: "执行结论"})` 完成时传入 `"执行结论"`。
- `receive_complete_synthesis({AE_OUT_DATA: "最终结论"})` 完成时传入 `"最终结论"`。
- `receive_complete_synthesis({AE_OUT_DATA: ""})` 以 error 完成。

在 `test_llm_payload.py` 的 `TestFillContent` 追加 `test_flow_output_schema_sends_template_directly`：按 flow 的真实包装方式构造 `{ident, out_data: {ident, excutor, out_data: {out_data: LLM_PLACEHOLDER}}}`，断言 instruction 含「将 {{LLM填写}} 整体替换为实际内容」，且 `fill_content("结论文本")` 后 `filled[AE_OUT_DATA][AE_OUT_DATA]` 等于 `{AE_OUT_DATA: "结论文本"}`。

- [ ] **Step 2: 运行测试，确认失败**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/Roles/test_flow_output_receive.py`
Expected: 3 个从 `AE_OUT_DATA` 读取的测试 FAIL（实际完成时传入空字符串），其余 2 个通过。

- [ ] **Step 3: 实现调用处与接收方法**

- `AEBaseContext.receive_chat`、`AEOrchestrator._create_subflow`：`out_schema={AE_OUT_DATA: LLM_PLACEHOLDER}`。
- `AEActionComplete.do_complete`：模板改为 `{AE_OUT_DATA: LLM_PLACEHOLDER}`。
- 三个接收方法：`data.get(AE_CONTENT)` 或 `data.get("synthesis")` 改为 `data.get(AE_OUT_DATA)`。
- 三处 User 信息里的「content 字段」「synthesis 字段」改为「返回内容」。
- 删除因此不再使用的 `AE_CONTENT` import。

- [ ] **Step 4: 运行测试，确认通过**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/Roles/test_flow_output_receive.py && /Users/tianjunqi/MiniConda/bin/python AEIQ/Context/Context/test_llm_payload.py`
Expected: `OK`（5 个）和 `OK`（16 个）。

- [ ] **Step 5: 静态检查与导入检查**

Run: `ruff check --no-cache <本任务改动的文件>`
Expected: 不新增问题（与 HEAD 对比）。导入检查同 Task 4 Step 6，输出 `import OK`。

---

### Task 6: flow 请求自身输出时直接传模板

取代 Task 5 中把整个 `out_schema` 传给 `generateFlowOutput` 的做法：`generateFlowOutput` 自己会把参数放进 `out_data`，再把 `{AE_OUT_DATA: 模板}` 传进去会出现两层同名的 `out_data`。

**Files:**
- Modify: `AEIQ/Roles/test_flow_output_receive.py`（改为测试请求侧与纯文本接收）
- Modify: `AEIQ/Context/Context/test_llm_payload.py`（结构测试改为单层）
- Modify: `AEIQ/Roles/RoleBase/AEAction/AEActionAnswer.py`
- Modify: `AEIQ/Roles/capability/execute/AERoleExecute.py`
- Modify: `AEIQ/Roles/RoleBase/AEAction/AEActionComplete.py`

**Interfaces:**
- Consumes: `AEFlowOutput.out_schema` 为 `{AE_OUT_DATA: 模板}`。
- Produces: 三处请求调用 `self.generateFlowOutput(functional, self.output.out_schema[AE_OUT_DATA])`，信封的 `out_data` 即模板；接收方法收到纯文本。

- [ ] **Step 1: 写失败的测试**

`AEIQ/Roles/test_flow_output_receive.py` 用最小宿主类（按 `AEFlowInfo.__init__` 初始化，`out_schema={AE_OUT_DATA: LLM_PLACEHOLDER}`，替换 `flow_complete` 与 `flow_send_request` 记录结果）分别调用 `do_answer`、`_summarize_step_result`、`do_complete`，断言发出的信封满足 `out_schema[AE_OUT_DATA] == LLM_PLACEHOLDER`。另保留三个接收方法收到纯文本的测试。

- [ ] **Step 2: 运行测试，确认失败**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/Roles/test_flow_output_receive.py`
Expected: 3 个请求侧测试 FAIL（实际得到 `{AE_OUT_DATA: LLM_PLACEHOLDER}`），4 个接收测试通过。

- [ ] **Step 3: 实现**

三处请求改为 `self.generateFlowOutput(functional, self.output.out_schema[AE_OUT_DATA])`；删除因此不再使用的 `LLM_PLACEHOLDER` import。

- [ ] **Step 4: 运行测试，确认通过**

Run: 三个测试文件
Expected: `OK`（7 个）、`OK`（16 个）、`OK`（3 个）。

- [ ] **Step 5: 静态检查与导入检查**

同 Task 5 Step 5。

---

### Task 7: `generateFlowOutput` 不传 `out_data` 时使用 flow 自身的模板

**Files:**
- Modify: `AEIQ/WorkFlows/FlowWork/test_flow_info.py`
- Modify: `AEIQ/WorkFlows/FlowWork/AEFlowInfo.py`（`generateFlowOutput`）
- Modify: `AEIQ/Roles/RoleBase/AEAction/AEActionAnswer.py`、`AEIQ/Roles/capability/execute/AERoleExecute.py`、`AEIQ/Roles/RoleBase/AEAction/AEActionComplete.py`（三处调用简写为 `self.generateFlowOutput(functional)`）

**Interfaces:**
- Produces: `generateFlowOutput(functional, out_data=None)`，`out_data` 为 None 时取 `self.output.out_schema[AE_OUT_DATA]`。

- [ ] **Step 1: 写失败的测试**

`test_flow_info.py`：`setUp` 里 flow 的 `out_schema` 设为 `{AE_OUT_DATA: "{{LLM填写}}"}`；`test_none_out_data_uses_flow_output_template` 断言不传 `out_data` 与显式传 None 时，信封的 `out_data` 都是 `"{{LLM填写}}"`。

- [ ] **Step 2: 运行测试，确认失败**

Run: `/Users/tianjunqi/MiniConda/bin/python AEIQ/WorkFlows/FlowWork/test_flow_info.py`
Expected: `test_none_out_data_uses_flow_output_template` FAIL（实际得到 `{}`）。

- [ ] **Step 3: 实现**

`generateFlowOutput` 中 `out_data is None` 时改为取 `self.output.out_schema[AE_OUT_DATA]`；三处请求自身输出的调用去掉第二个参数。

- [ ] **Step 4: 运行测试，确认通过**

Run: 三个测试文件
Expected: `OK`（3 个）、`OK`（16 个）、`OK`（7 个）。

- [ ] **Step 5: 静态检查与导入检查**

同 Task 5 Step 5。

---

### Task 8: instruction 的填写规则改为客观准确的说明

**Files:**
- Modify: `AEIQ/Context/Context/AELLMPayload.py`（`to_llm_request_dic` 的两种指令）
- Modify: `AEIQ/Context/Context/test_llm_payload.py`（预期文案同步）

原来的规则只有「将 `"{{LLM填写}}"` 整体替换为实际值」，没有说明按什么填写。JSON 结构指令与文本结构指令改为 Global Constraints 中的文案：说明 `"{{LLM填写}}"` 表示该字段的值待填写，按用户消息中对应字段的说明填写，值的内容和类型都以说明为准，所有 `"{{LLM填写}}"` 都必须替换。

- [ ] **Step 1: 更新测试里的预期文案**（5 个指令相关测试）
- [ ] **Step 2: 运行确认失败**：5 个 FAIL
- [ ] **Step 3: 修改两种指令**
- [ ] **Step 4: 运行确认通过**：`OK`（16 个）
- [ ] **Step 5: 静态检查**：`ruff check --no-cache` 通过

---

### Task 9: 占位符改为自解释的 `{{LLM填写}}`

**Files:**
- Modify: `AEIQ/Context/Context/AELLMPayload.py`（常量取值；两种指令改为引用常量）
- Modify: `AEIQ/Context/Context/test_llm_payload.py`（预期文案改为引用常量）

`LLM_PLACEHOLDER` 由 `"{{}}"` 改为 `"{{LLM填写}}"`。指令文案不再写死占位符字面量，改为用 f-string 引用 `LLM_PLACEHOLDER`，代码里占位符只定义一处。测试的预期同样引用常量。

- [ ] **Step 1: 测试预期改为引用常量**
- [ ] **Step 2: 只改常量后运行**：5 个指令测试 FAIL，证明指令必须引用常量
- [ ] **Step 3: 指令改为引用常量**
- [ ] **Step 4: 运行确认通过**：`OK`（3 个、16 个、7 个）
- [ ] **Step 5: 静态检查**：`ruff check --no-cache` 通过

---

### Task 10: 必须返回的字段明确写出，回包缺字段时自动重新请求

**Files:**
- Create: `AEIQ/Context/Context/test_llm_client.py`
- Modify: `AEIQ/Context/Context/AELLMPayload.py`（`fill_content` 记录未通过校验的原因 `fill_error`）
- Modify: `AEIQ/Context/Context/AELLMClient.py`（`send_llm_request` 回包不完整时重新请求，最多 `MAX_ATTEMPTS = 3` 次）
- Modify: 各请求的 User 信息（决策、选择脚本类型、生成脚本、脚本验证、角色信息、目标优化、串行拆解、并行拆解、生成目标）

**Interfaces:**
- Produces: `AELLMPayload.fill_error: str`，`fill_content` 未通过校验时为原因，通过时为空字符串。
- Produces: `AELLMClient.MAX_ATTEMPTS = 3`；`send_llm_request` 在 `payload.fill_error` 非空时重新请求，达到上限后返回最后一次的信封。

- [ ] **Step 1: 写失败的测试**（`test_llm_client.py`，用按顺序返回预设回包的假客户端替换网络调用）
  - 回包完整：只请求 1 次。
  - 回包缺字段、占位符未替换、回包不是 JSON：重新请求，第二次完整时返回完整结果，共请求 2 次。
  - 始终不完整或请求始终失败：请求 3 次后返回 `{}`。
- [ ] **Step 2: 运行确认失败**
- [ ] **Step 3: 实现 `fill_error` 与重新请求**
- [ ] **Step 4: 运行确认通过**
- [ ] **Step 5: 改写各请求的 User 信息**：以「必须返回以下 N 个字段，缺一不可：」开头，每个字段一行，字段说明保持客观准确、无指向性。
- [ ] **Step 6: 全部测试、静态检查、导入检查、括号核对**

---

### Task 11: 删除本次工作新增的测试脚本

按用户要求，删除 Task 1 至 Task 10 中新增的 4 个测试脚本：`test_flow_info.py`、`test_llm_payload.py`、`test_flow_output_receive.py`、`test_llm_client.py`。仓库内不保留本次新增的测试脚本。删除前的最后一次运行结果为 4 个文件共 34 个测试全部通过。
