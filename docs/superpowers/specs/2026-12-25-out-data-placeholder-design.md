# out_data 占位符统一为 {{LLM填写}}，支持 map / list / string 设计

## Intent & Why

现在 LLM 输出模板的占位符是 `<|描述|>`，描述写在占位符里；同时绝大多数调用方又在 User 信息里把字段含义写了一遍，含义有两处来源。`out_data` 的类型标注是 dict，string 形态实际走不通：发给 LLM 的结构会退化成 `{}`，回填时被当成非法模板。

改为：模板只保留 key、结构和占位符，占位符统一为 `{{LLM填写}}`，每个值的含义只在 User 信息里说明。`generateFlowOutput` 只接收并包装 map / list / string 三种形态，不处理值的含义。组装 instruction 时按类型区分 JSON 与 String。

## Goals

- 占位符统一为常量 `LLM_PLACEHOLDER = "{{LLM填写}}"`，值的位置只放占位符。嵌套时保留容器结构，每个叶子值都是 `{{LLM填写}}`。string 形态整个 `out_data` 就是一个值的位置，内容为 `{{LLM填写}}`。
- `generateFlowOutput(functional, out_data)` 接受 dict / list / str / None，只做包装。不传时使用 flow 自身 `out_schema` 中 `AE_OUT_DATA` 对应的模板；其他类型直接抛 `TypeError`。
- `to_llm_request_dic` 按 `out_data` 的类型组装 instruction：
  - dict / list：JSON 结构指令。规则说明 `"{{LLM填写}}"` 表示该字段的值待填写，按用户消息中对该字段的说明填写，值的内容和类型都以说明为准，所有 `"{{LLM填写}}"` 都必须替换。
  - str：模板就是 `"{{LLM填写}}"`，发文本结构指令，不发 JSON 结构。
- `fill_content` 支持 string 模板：把 LLM 回复的文本写入 `out_data`。
- `fill_content` 增加占位符校验：回填结果里只要有值仍为 `{{LLM填写}}`，就视为未填充。dict 模板写入 `{}`，list 模板写入 `[]`，string 模板写入空字符串，并打印 warning。
- 所有调用方改用 `LLM_PLACEHOLDER`。action catalog 的 User 信息补上每个行动的含义。
- flow 自身的 `out_schema` 统一为 `{AE_OUT_DATA: 模板}`，包括根对话和子 flow。请求自身输出时，包括作答、脚本总结、完成汇总，把 `out_schema` 中 `AE_OUT_DATA` 对应的模板直接传给 `generateFlowOutput`，信封的 `out_data` 里就是模板本身，不再多包一层。LLM 按模板直接返回，接收方法收到的是模板对应的输出。
- 删除 `llm_generate`、`LLM_PLACEHOLDER_RE`。`is_llm_placeholder` 改为判断值是否等于 `{{LLM填写}}`，供回填校验使用。

## Non-goals

- 不改 `_match_and_extract` 的字段名包含匹配规则。
- 不校验值的类型和内容是否符合 User 信息里的含义，例如是否为整数。这类校验仍由各流程的回包方法负责。
- 不改 flow 的回包路由，包括 ident 和 funcationkey。
- 除 flow 自身输出外，其他调用保持 dict 形态的模板。
- 不改 llms 服务。
- string 回复不剥离代码块围栏，靠指令约束，实际出现后再加。

## Constraints

- `{{LLM填写}}` 在 JSON 里是字符串值，位于模板的值位置，LLM 需要连同引号整体替换。
- LLM 服务对非 JSON 回复原样返回文本，因为 `parse_content_json` 解析失败时返回原文。形如数字的纯文本会被解析成数字，回填时需要转回字符串。
- 仓库没有 pytest。测试采用 unittest 风格的独立脚本，与 `AEIQ/Network/Socket/test_packet.py` 一致，用 `python <文件>` 运行。
- string 形态的约定：`out_data` 传 `LLM_PLACEHOLDER`。str 原样作为模板发给 LLM，不做改写。

## Approaches

- **采纳：调用方写常量，`generateFlowOutput` 只包装**。调用方在值的位置直接写 `LLM_PLACEHOLDER`，string 形态直接把 `LLM_PLACEHOLDER` 作为 `out_data`，发出的模板在调用处可见。`generateFlowOutput` 只负责类型检查和包装。代价：13 处调用都要改一行。
- **否决 A：由 `generateFlowOutput` 自动把所有值改成 `{{LLM填写}}`**。调用方看不到最终发出的模板，也和「只管理 key 与结构」不符。
- **否决 B：string 也按 JSON 结构返回，模板为 `"{{LLM填写}}"`**。模型需要把自由文本包进 JSON 字符串，转义出错的风险高。string 形态应按文本结构返回。

## 设计细节

### instruction 组装（`to_llm_request_dic`）

`_deepest_out_data_node` 取到最内层 `out_data` 后，按类型分支。

dict 或 list：

```
必须以下面的完整 JSON 结构返回，字段名逐字符精确一致，不得增删改任何字符。
规则：
1. "{{LLM填写}}" 表示该字段的值待填写。按用户消息中对该字段的说明填写，值的内容和类型都以说明为准；
2. 所有 "{{LLM填写}}" 都必须替换，不得保留；
3. 数组含单个模板元素时，可生成多个同结构元素。

JSON 结构：
<模板的 JSON>
```

str：

```
必须按下面的结构返回。{{LLM填写}} 表示待填写的内容，按用户消息中的说明填写，不得输出其他内容。

结构：
{{LLM填写}}
```

### 回填（`fill_content`）

`fill_content` 先校验回包与模板是否完整匹配，全部通过后才修改 `out_data`。任何一项不通过都不写入回包内容。

完整匹配的条件：

- 模板里的每个字段名都能在回包中找到对应字段。沿用现有规则：回包的字段名包含模板的字段名即算对应，回包里多出的字段忽略。
- 结构一致：模板是 dict 的位置，回包也必须是 dict；模板是 list 的位置，回包也必须是 list。
- 回包里没有任何值仍为 `{{LLM填写}}`。
- string 模板：回包必须是文本，且内容不是 `{{LLM填写}}`。数字、布尔等标量视为文本，写入时转成字符串。

校验通过后，把回包的值写入模板对应的值位置，字段名以模板为准。

不匹配时按下表写入 `out_data`，三种情况都打印 warning：

| 模板类型 | 写入 `out_data` 的内容 |
| --- | --- |
| dict | `{}` |
| list | `[]` |
| string | 空字符串 |

### `generateFlowOutput`

签名改为 `out_data: Union[dict, list, str, None] = None`。结构仍为 `{ident, funcationkey, out_data}`，不改 `out_data` 的内容。不传 `out_data` 时，取 `self.output.out_schema[AE_OUT_DATA]`，即 flow 自身的输出模板。

### 调用方

- 13 处 `generateFlowOutput` 调用，以及 `AEBaseContext.receive_chat`、`AEOrchestrator._create_subflow` 里构造 `out_schema` 的地方：把 `llm_generate(...)` 换成 `LLM_PLACEHOLDER`，删除不再使用的 import。
- 各处的 User 信息不变，只有 action catalog 需要补内容。
- flow 自身的输出：
  - `AEBaseContext.receive_chat`、`AEOrchestrator._create_subflow`：`out_schema={AE_OUT_DATA: LLM_PLACEHOLDER}`，其中 `AE_OUT_DATA` 对应的值就是模板。
  - `AEActionAnswer.do_answer`、`AERoleExecute._summarize_step_result`、`AEActionComplete.do_complete`：调用 `self.generateFlowOutput(functional)`，不传 `out_data`，由 `generateFlowOutput` 取 flow 自身的模板，不把整个 `out_schema` 包进信封。
  - 三处请求的 User 信息里「content 字段」「synthesis 字段」改为「返回内容」。
  - 回包后接收方法拿到的是文本，按纯文本读取。

以作答请求为例，发出去的结构是：

```
out_data                      flow_send_request 的外层包装
  ident / excutor             generateFlowOutput 的信封
  out_data                    信封里放 LLM 输出的位置
    {{LLM填写}}                      模板，LLM 直接按它返回文本
```

### action catalog

模板改为 `{行动名: LLM_PLACEHOLDER}`。User 信息列出每个行动的含义，内容取自 `ACTION_DESCRIPTIONS`：

```
围绕【当前任务】，为下列每个行动填写适用条件与禁止事项，各行动独立描述，不相互引用。
字段含义：
- clarify_role：【当前任务】需要角色与职责范围时必选；界定角色身份与职责范围
- …
```

### 测试

两个测试文件，文件内把仓库根目录和 `AEIQ/` 加入 `sys.path`，按服务运行时的方式导入顶层包。

- `AEIQ/Context/Context/test_llm_payload.py`
  - dict 模板：instruction 含 `"{{LLM填写}}"` 和新的规则 1。
  - list 模板：instruction 含单个模板元素的 JSON。
  - str 模板：instruction 含 `{{LLM填写}}` 和「将 {{LLM填写}} 整体替换为实际内容」，不含 JSON 结构。
  - `fill_content`：dict 模板和 list 模板的回填结果正确。
  - string 模板：str、标量、dict、None 四种回复分别写入预期内容。
  - 占位符校验：dict、嵌套 dict、list 的回填结果里有值仍为 `{{LLM填写}}` 时分别得到 `{}`、`{}`、`[]`。string 模板的回复为 `{{LLM填写}}` 时得到空字符串。
- `AEIQ/WorkFlows/FlowWork/test_flow_info.py`
  - dict、list、str 原样放入 `out_data`，None 变成 `{}`。
  - 传入 int 等不支持的类型时抛 `TypeError`。
