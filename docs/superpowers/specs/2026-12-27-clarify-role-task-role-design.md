# clarify_role：角色信息改为一段表述，保存在 task_role 设计

## Intent & Why

`clarify_role` 原先让 LLM 分两个字段（`title` / `responsibility`）生成角色信息，经 `role_brief()` 组装成 system 消息注入该 flow 之后的每一次请求。

改为：LLM 根据【当前任务】一次生成一段完整表述——当前 LLM 的角色是什么，包括能力范围与禁止事项——保存在 `task_role`，发起方请求把它作为首条 system 消息注入。`clarify_role` 仍在当前 flow 原地执行，回包后标记已执行并回到决策循环；回包为空以错误完成本 flow。`title` / `responsibility` 与 `role_brief()` 删除。

## Goals

- `do_clarify`：输出模板直接是一个 string 占位符（不包 JSON 字段）；User 信息要求一段完整表述（角色身份 + 能力范围 + 禁止事项），客观、完整，不包含【当前任务】本身。
- `AEActionClarify` 持有 `task_role`（任务角色）属性，默认空串。
- `receiveRoleInfomation`：内容非空 → 写入 `task_role`，返回 True；为空 → `flow_complete("生成 '角色信息'，llm 未返回", error)`，返回 False。
- `AEOrchestrator.receiveRoleInfomation`：成功后 `mark_action_used(clarify_role)`、`orchestrate()`；可用行动数量变化后 `request_action_catalog` 会按数量不一致重新生成 catalog，无需显式清除。
- `flow_send_request` 发起方分支（`payload.deepth == self.deepth`）：`task_role` 非空时作为首条 system 消息注入。
- 日志的 flow 标签由 `self.title` 改为 `self.ident[:8]`（约 26 处、10 个文件）。
- `AEFlow.flow_complete_info` 去掉 `title` / `responsibility`；`AEContextCenter.handle_chat_list` 去掉 `title`。
- `AEFlowKeys`：删除不再使用的 `AE_TITLE` / `AE_RESPONSIBILITY`。
- 删除 `AERole.role_brief()` 与 `AERole.flow_description()` 覆写。

## Non-goals

- 不改 `do_optimize` 的 User 信息（"根据当前角色身份与能力范围……"）与其他行动的 prompt 文案。
- 不改其余行动的路由。

## Constraints

- 仓库没有 pytest：测试采用 unittest 风格独立脚本，`python AEIQ/test_clarify_role.py` 运行；LLM 请求经 delegate 替身截获，不调用真实 LLM。
- `AEFlow` / `AEFlowDelegateImpl` 等基类此前直接引用 `self.title`（仅因具体 flow 都混入 `AEActionClarify` 才可用）；删除属性后这些引用必须一并改掉，否则第一条日志即 AttributeError。

## Approaches

- **采纳：原地执行 + `task_role` 注入**。`clarify_role` 在当前 flow 原地执行，回包写入 `task_role` 后继续决策，该 flow 之后的每次请求都带上角色信息。
- **否决 A：在子 flow 执行，角色信息作为子 flow 结果完成子 flow**。父 flow 的 `task_role` 为空，注入不会生效；中途曾按此实现，后改回。
- **否决 B：保留 `title` / `responsibility` 作日志标签**。两个字段不再由 LLM 生成，日志标签会是空的 `[]`。
- **否决 C：角色信息包成单字段 JSON（`{role_info: …}`）**。一段自由文本包进 JSON 字符串，转义出错的风险高；string 形态应按文本结构返回（与 out_data 占位符设计的结论一致）。
